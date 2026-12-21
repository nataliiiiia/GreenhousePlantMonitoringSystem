from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any

from greenhouse.config import CONFIG
from greenhouse.domain.models import MissionResult
from proto import greenhouse_pb2

from .driver import RobotDriver
from .ports import CommandLink
from .runner import MissionRunner

logger = logging.getLogger(__name__)

RTB_SENTINEL = 'RTB'


def is_rtb_mission(mission_id: str) -> bool:
    return mission_id == RTB_SENTINEL or mission_id.startswith('RTB:')


class AgentDaemon:
    BUFFER_SYNC_INTERVAL_SEC = 10.0
    RESULT_RETRY_SEC = 120.0
    RESULT_RETRY_INTERVAL_SEC = 3.0

    def __init__(self, robot_id: str, runner: MissionRunner, driver: RobotDriver, link: CommandLink, buffer: Any = None) -> None:
        self._robot_id = robot_id
        self._runner = runner
        self._driver = driver
        self._link = link
        self._buffer = buffer
        self._last_sync = 0.0

    def report_result(self, mission_id: str, result: MissionResult, shutdown_event: threading.Event | None = None) -> bool:
        deadline = time.monotonic() + self.RESULT_RETRY_SEC
        while True:
            if self._link.report_mission_result(self._robot_id, mission_id, result):
                return True
            if time.monotonic() >= deadline or (shutdown_event is not None and shutdown_event.is_set()):
                logger.error('[%s] Результат місії %s не доставлено.', self._robot_id, mission_id)
                return False
            time.sleep(self.RESULT_RETRY_INTERVAL_SEC)

    def sync_pending(self, force: bool = False) -> int:
        if self._buffer is None:
            return 0
        now = time.monotonic()
        if not force and now - self._last_sync < self.BUFFER_SYNC_INTERVAL_SEC:
            return 0
        self._last_sync = now
        try:
            if not self._buffer.fetch_all():
                return 0
            sent = self._link.sync_buffer(self._robot_id, self._buffer)
        except Exception:
            logger.exception('[%s] Не вдалось дослати дані з буфера.', self._robot_id)
            return 0
        if sent:
            logger.info('[%s] Дослано на сервер %d записів, зібраних без зв\'язку.', self._robot_id, sent)
        return sent

    def run(
        self, stop_event: threading.Event, shutdown_event: threading.Event | None = None
    ) -> None:
        mission_queue: queue.Queue[tuple[int, str, list[str]]] = queue.Queue()
        stop_lock = threading.Lock()
        stop_generation = [0]
        shutdown_event = shutdown_event or threading.Event()
        cv_status = [greenhouse_pb2.CV_STATUS_IDLE]
        held: list[str] = []

        def _active_ids() -> list[str]:
            with stop_lock:
                return [m for m in held if m != RTB_SENTINEL]

        def _release(mission_id: str) -> None:
            with stop_lock:
                if mission_id in held:
                    held.remove(mission_id)

        def _drain_queue() -> None:
            while True:
                try:
                    _, mission_id, _ = mission_queue.get_nowait()
                except queue.Empty:
                    return
                if mission_id in held:
                    held.remove(mission_id)

        def _on_start(mission_id: str, targets: list[str]) -> None:
            with stop_lock:
                held.append(mission_id)
                mission_queue.put((stop_generation[0], mission_id, targets))

        def _on_stop() -> None:
            with stop_lock:
                stop_generation[0] += 1
                stop_event.set()
                self._driver.halt()
                _drain_queue()

        def _on_return_to_base(base_node_id: str, rtb_mission_id: str = '') -> None:
            mission_id = rtb_mission_id or RTB_SENTINEL
            with stop_lock:
                stop_event.set()
                self._driver.stop_wheels()
                held.append(mission_id)
                mission_queue.put((stop_generation[0], mission_id, [base_node_id]))

        def _on_link_lost() -> None:
            if CONFIG.navigation.link_loss_action == 'continue':
                logger.warning("[%s] Зв'язок втрачено, місію буде продовжено без підключення до диспечера.", self._robot_id)
                return
            logger.error("[%s] Зв'язок втрачено.", self._robot_id)
            _on_stop()

        self._link.start_telemetry_loop(
            robot_id=self._robot_id,
            get_pose=self._driver.get_pose,
            get_cv_status=lambda: cv_status[0],
            on_start_mission=_on_start,
            on_stop=_on_stop,
            on_return_to_base=_on_return_to_base,
            on_link_lost=_on_link_lost,
            shutdown_event=shutdown_event,
            get_active_mission_ids=_active_ids,
            get_battery=self._driver.battery_level,
        )

        logger.info('[%s] Агент у режимі очікування команд від диспетчера...', self._robot_id)

        try:
            while not shutdown_event.is_set():
                try:
                    generation, mission_id, targets = mission_queue.get(timeout=0.5)
                except queue.Empty:
                    self.sync_pending()
                    continue
                with stop_lock:
                    if generation != stop_generation[0]:
                        if mission_id in held:
                            held.remove(mission_id)
                        continue
                    stop_event.clear()
                    self._driver.resume()
                try:
                    self.handle_command(mission_id, targets, stop_event, cv_status)
                finally:
                    _release(mission_id)
                    self.sync_pending(force=True)

        except KeyboardInterrupt:
            shutdown_event.set()
            self._driver.stop_wheels()

    def handle_command(
        self,
        mission_id: str,
        targets: list[str],
        stop_event: threading.Event,
        cv_status: list[int],
    ) -> MissionResult | None:
        
        if is_rtb_mission(mission_id):
            cv_status[0] = greenhouse_pb2.CV_STATUS_IDLE
            target_base = targets[0] if targets else 'Base'
            rtb = MissionResult()
            try:
                reason = self._runner.return_to_base_reason(base_node_id=target_base, stop_event=stop_event)
            except Exception as exc:
                self._on_command_error(f'Помилка під час повернення на стоянку {target_base}', exc, cv_status)
                reason = f'помилка агента: {type(exc).__name__}: {exc}'
            if stop_event.is_set():
                return None
            if reason is None:
                rtb.returned_to_start = True
            else:
                rtb.skip(target_base, reason)
            if mission_id != RTB_SENTINEL:
                self.report_result(mission_id, rtb)
            return None

        cv_status[0] = greenhouse_pb2.CV_STATUS_ANALYZING
        result = MissionResult()
        try:
            self._runner.run(targets, stop_event=stop_event, result=result)
            cv_status[0] = greenhouse_pb2.CV_STATUS_IDLE
        except Exception as exc:
            self._on_command_error('Обхід аварійно перервано', exc, cv_status)
            for target in targets:
                if target not in result.scanned:
                    result.skip(target, f'помилка агента: {type(exc).__name__}: {exc}')
            result.returned_to_start = False

        if not result.stopped and not stop_event.is_set():
            self.report_result(mission_id, result)
        return result

    def _on_command_error(self, what: str, exc: Exception, cv_status: list[int]) -> None:
        logger.exception('[%s] %s: %s', self._robot_id, what, exc)
        cv_status[0] = greenhouse_pb2.CV_STATUS_ERROR
        try:
            self._driver.stop_wheels()
        except Exception:
            logger.exception('[%s] Не вдалося зупинити колеса.', self._robot_id)
        self._link.report_event(
            self._robot_id,
            f'{what}. Робоплатформу зупинено. Деталі: {type(exc).__name__}: {exc}',
            'ERROR',
        )
 