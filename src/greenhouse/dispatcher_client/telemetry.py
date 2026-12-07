from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import grpc

from greenhouse.config import CONFIG
from greenhouse.security import is_valid_id, is_valid_mission_id
from proto import greenhouse_pb2

logger = logging.getLogger(__name__)


def _command_name(value: int) -> str:
    try:
        return greenhouse_pb2.CommandType.Name(value)
    except ValueError:
        return str(value)


def parse_start(cmd: greenhouse_pb2.ControlCommand) -> tuple[str, list[str]]:
    if cmd.WhichOneof('payload') != 'start_mission':
        raise ValueError('START_MISSION без даних start_mission')
    mission_id = cmd.start_mission.mission_id
    targets = list(cmd.start_mission.target_node_ids)
    if not is_valid_mission_id(mission_id):
        raise ValueError(f'START_MISSION з некоректним mission_id: {mission_id!r}')
    if not targets:
        raise ValueError(f'START_MISSION {mission_id}: порожній список цілей')
    bad = [t for t in targets if not is_valid_id(t)]
    if bad:
        raise ValueError(f'START_MISSION {mission_id}: некоректні ID цілей {bad!r}')
    return mission_id, targets


def parse_return_to_base(cmd: greenhouse_pb2.ControlCommand) -> tuple[str, str]:
    has_payload = cmd.WhichOneof('payload') == 'return_to_base'
    base_node = (cmd.return_to_base.base_node_id if has_payload else '') or 'Base'
    mission_id = cmd.return_to_base.mission_id if has_payload else ''
    if not is_valid_id(base_node):
        raise ValueError(f'RETURN_TO_BASE з некоректним base_node_id: {base_node!r}')
    if mission_id and not is_valid_mission_id(mission_id):
        raise ValueError(f'RETURN_TO_BASE з некоректним mission_id: {mission_id!r}')
    return base_node, mission_id


class TelemetryLink:
    def __init__(
        self,
        stub,
        robot_id: str,
        get_pose: Callable[[], tuple[float, float, float]],
        get_cv_status: Callable[[], int],
        on_start_mission: Callable[[str, list[str]], None],
        on_stop: Callable[[], None],
        on_return_to_base: Callable[[str, str], None],
        shutdown_event: threading.Event,
        on_link_lost: Callable[[], None] | None = None,
        link_timeout_sec: float = CONFIG.navigation.link_timeout_sec,
        get_active_mission_ids: Callable[[], list[str]] | None = None,
        get_battery: Callable[[], float] | None = None,
    ) -> None:
        
        self._stub = stub
        self._robot_id = robot_id
        self._get_pose = get_pose
        self._get_cv_status = get_cv_status
        self._on_start_mission = on_start_mission
        self._on_stop = on_stop
        self._on_return_to_base = on_return_to_base
        self._on_link_lost = on_link_lost
        self._shutdown = shutdown_event
        self._link_timeout_sec = link_timeout_sec
        self._get_active_ids = get_active_mission_ids
        self._get_battery = get_battery

        self._last_msg = time.monotonic()
        self._link_ok = True
        self._worker: threading.Thread | None = None
        self._current_call: grpc.Future | None = None
        self._call_lock = threading.Lock()
        self._last_pose: tuple[float, float, float] | None = None

    def start(self) -> threading.Thread:
        thread = self._spawn_worker()
        threading.Thread(target=self._watchdog, name=f'watchdog-{self._robot_id}', daemon=True).start()
        return thread

    def _telemetry(self):
        robot_id = self._robot_id
        pose_error_logged = False
        while not self._shutdown.is_set():
            try:
                x, y, theta = self._get_pose()
                cv_status = self._get_cv_status()
                self._last_pose = (x, y, theta)
                if pose_error_logged:
                    logger.info('[%s] Читання пози відновлено.', robot_id)
                    pose_error_logged = False
            except Exception:
                if not pose_error_logged:
                    logger.exception('[%s] Не вдалося зчитати позу для телеметрії.', robot_id)
                    pose_error_logged = True
                if self._last_pose is None:
                    time.sleep(1.0)
                    continue
                x, y, theta = self._last_pose
                cv_status = greenhouse_pb2.CV_STATUS_ERROR
            try:
                active_ids = list(self._get_active_ids()) if self._get_active_ids else []
            except Exception:
                logger.exception('[%s] Не вдалося отримати список активних завдань.', robot_id)
                active_ids = []
            try:
                battery = float(self._get_battery()) if self._get_battery else 100.0
            except Exception:
                logger.exception('[%s] Не вдалося прочитати заряд батареї.', robot_id)
                battery = 100.0
            yield greenhouse_pb2.TelemetryData(
                robot_id=robot_id,
                x=x,
                y=y,
                theta=theta,
                battery_level=battery,
                cv_status=cv_status,
                wifi_signal_dbm=-55,
                timestamp_ms=int(time.time() * 1000),
                active_mission_ids=active_ids,
            )
            time.sleep(1.0)

    def _dispatch(self, cmd: greenhouse_pb2.ControlCommand) -> None:
        if cmd.command == greenhouse_pb2.COMMAND_EMERGENCY_STOP:
            logger.warning('[%s] EMERGENCY_STOP: %s', self._robot_id, cmd.message)
            self._on_stop()
        elif cmd.command == greenhouse_pb2.COMMAND_RETURN_TO_BASE:
            self._on_return_to_base(*parse_return_to_base(cmd))
        elif cmd.command == greenhouse_pb2.COMMAND_START_MISSION:
            mission_id, targets = parse_start(cmd)
            self._on_start_mission(mission_id, targets)
        elif cmd.command == greenhouse_pb2.COMMAND_CONTINUE:
            pass
        else:
            raise ValueError(f'невідома команда {cmd.command}')

    def _run_stream(self) -> None:
        robot_id = self._robot_id
        try:
            call = self._stub.StreamTelemetry(self._telemetry())
            with self._call_lock:
                self._current_call = call
            for cmd in call:
                self._last_msg = time.monotonic()
                if not self._link_ok:
                    self._link_ok = True
                    logger.info("[%s] Зв'язок із диспетчером відновлено.", robot_id)
                try:
                    self._dispatch(cmd)
                except Exception:
                    logger.exception('[%s] Команду %s відкинуто: %s', robot_id, _command_name(cmd.command), cmd)
        except grpc.RpcError as exc:
            if not self._shutdown.is_set():
                logger.warning('[%s] Стрім телеметрії обірвано (%s).', robot_id, exc.code().name)
        except Exception:
            logger.exception('[%s] Неочікувана помилка стріму телеметрії.', robot_id)
        finally:
            with self._call_lock:
                self._current_call = None

    def _worker_loop(self) -> None:
        try:
            while not self._shutdown.is_set():
                self._run_stream()
                if not self._shutdown.is_set():
                    time.sleep(2.0)
        finally:
            if not self._shutdown.is_set():
                logger.critical(
                    '[%s] Потік команд диспетчера аварійно завершився. Watchdog перезапустить його.',
                    self._robot_id,
                )

    def _spawn_worker(self) -> threading.Thread:
        thread = threading.Thread(target=self._worker_loop, name=f'telemetry-{self._robot_id}', daemon=True)
        self._worker = thread
        thread.start()
        return thread

    def _check_link(self) -> None:
        thread = self._worker
        if thread is not None and not thread.is_alive() and not self._shutdown.is_set():
            self._spawn_worker()
            logger.warning('[%s] Потік команд перезапущено.', self._robot_id)

        silent_for = time.monotonic() - self._last_msg
        if self._link_ok and silent_for > self._link_timeout_sec:
            self._link_ok = False
            logger.error("[%s] Немає зв'язку з диспетчером %.1f с.", self._robot_id, silent_for)
            with self._call_lock:
                call = self._current_call
            if call is not None:
                call.cancel()
            if self._on_link_lost is not None:
                try:
                    self._on_link_lost()
                except Exception:
                    logger.exception('[%s] Помилка в on_link_lost', self._robot_id)

    def _watchdog(self) -> None:
        while not self._shutdown.is_set():
            try:
                self._check_link()
            except Exception:
                logger.exception('[%s] Помилка watchdog', self._robot_id)
            time.sleep(0.5)
