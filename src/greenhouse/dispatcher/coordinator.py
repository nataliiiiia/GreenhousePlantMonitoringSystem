from __future__ import annotations

import logging
import threading
import time

from greenhouse.config import CONFIG
from greenhouse.domain.models import DiagnosisRecord, MissionStatus, TelemetrySnapshot
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2

from .aisles import AisleRegistry
from .commands import (
    CommandBus,
    heartbeat_command,
    return_to_base_command,
    start_mission_command,
    stop_command,
)

logger = logging.getLogger(__name__)

MISSION_ACK_GRACE_MS = 10_000
MISSION_MAX_QUEUE_MS = 10 * 60_000
POSE_MAX_AGE_MS = 3_000

_RESULT_TITLES = {
    MissionStatus.COMPLETED: ('Обхід завершено', 'INFO'),
    MissionStatus.PARTIAL: ('Обхід завершено частково', 'WARN'),
    MissionStatus.FAILED: ('Обхід не вдався', 'ERROR'),
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def is_rtb_mission_id(mission_id: str) -> bool:
    return mission_id.startswith('RTB:')


class FleetCoordinator:
    def __init__(
        self,
        db: ServerDatabase,
        graph_repo: GraphRepository,
        bus: CommandBus,
        aisles: AisleRegistry,
        low_battery_threshold: float = CONFIG.navigation.low_battery_threshold,
    ) -> None:
        self._db = db
        self._graph_repo = graph_repo
        self._bus = bus
        self._aisles = aisles
        self._low_battery_threshold = low_battery_threshold
        self._pushed_at: dict[str, int] = {}
        self._pushed_lock = threading.Lock()

    def _note_pushed(self, mission_id: str, now_ms: int) -> None:
        with self._pushed_lock:
            self._pushed_at[mission_id] = now_ms

    def _forget_pushed(self, mission_ids) -> None:
        with self._pushed_lock:
            for mission_id in mission_ids:
                self._pushed_at.pop(mission_id, None)

    def emergency_stop(self, robot_id: str, reason: str) -> tuple[bool, str]:
        now_ms = _now_ms()
        self._db.missions.mark_robot_stopped(robot_id)
        if self._bus.push(robot_id, stop_command(reason, now_ms)):
            self._db.logs.add_log(robot_id, 'Оператор зупинив робоплатформу', now_ms, 'WARN')
            return True, ''
        
        error = "Робоплатформа не на зв'язку, команду зупинки не доставлено"
        self._db.logs.add_log(robot_id, f'Не вдалося зупинити: {error}', now_ms, 'ERROR')
        return False, error

    def return_to_base(self, robot_id: str) -> tuple[bool, str]:
        now_ms = _now_ms()
        base_node = self._db.robots.get_robot_base_node(robot_id)
        self._db.missions.request_return_to_base(robot_id, base_node, now_ms)
        self._db.logs.add_log(robot_id, f'Оператор відправив робоплатформу на стоянку ({base_node})', now_ms, 'WARN')

        if not self._bus.is_connected(robot_id):
            return False, base_node
        
        rtb = self._db.missions.consume_return_to_base_request(robot_id)
        if rtb is None:
            return True, base_node
        
        rtb_id, rtb_node = rtb
        self._note_pushed(rtb_id, now_ms)
        delivered = self._bus.push(
            robot_id, return_to_base_command(rtb_node, now_ms, 'Return to base by operator', rtb_id)
        )
        if delivered:
            self._db.logs.add_log(robot_id, f'Робоплатформа отримав команду їхати на стоянку ({rtb_node})', now_ms)
        return delivered, base_node

    def assign_route(self, robot_id: str, mission_id: str, targets: list[str], priority: int) -> str | None:
        graph = self._graph_repo.load_if_changed()
        unknown_nodes = [n for n in targets if n not in graph.nodes]
        if unknown_nodes:
            return f'Невідомі вузли графа: {unknown_nodes}'
        
        now_ms = _now_ms()
        self._db.missions.save_mission(
            mission_id=mission_id,
            robot_id=robot_id,
            target_node_ids=targets,
            priority=priority,
            created_at_ms=now_ms,
        )
        self._db.logs.add_log(robot_id, f'Нове завдання: оглянути {'; '.join(targets)}', now_ms)
        return None

    def record_event(self, robot_id: str, message: str, level: str) -> None:
        self._db.logs.add_log(robot_id, message, _now_ms(), level)

    def record_mission_result(
        self,
        robot_id: str,
        mission_id: str,
        status: MissionStatus,
        scanned: list[str],
        skipped: dict[str, str],
        returned_to_start: bool,
    ) -> str | None:
        self._forget_pushed([mission_id])
        if is_rtb_mission_id(mission_id):
            return self._record_rtb_result(robot_id, mission_id, status, skipped, returned_to_start)
        result = {
            'status': status,
            'scanned': scanned,
            'skipped': skipped,
            'returned_to_start': returned_to_start,
        }
        if not self._db.missions.save_mission_result(mission_id, robot_id, status, result):
            return f'Місію {mission_id} робоплатформи {robot_id} не знайдено'

        title, level = _RESULT_TITLES[status]
        summary = f'{title}: оглянуто рослин: {len(scanned)}'
        if skipped:
            details = '; '.join(f'{node} ({reason})' for node, reason in skipped.items())
            summary += f', пропущено {len(skipped)}: {details}'
        if not returned_to_start:
            summary += '. Не вдалося повернутися на місце старту'
        self._db.logs.add_log(robot_id, summary, _now_ms(), level)
        return None

    def _record_rtb_result(
        self,
        robot_id: str,
        mission_id: str,
        status: MissionStatus,
        skipped: dict[str, str],
        returned_to_start: bool,
    ) -> str | None:
        arrived = status == MissionStatus.COMPLETED
        final = MissionStatus.AT_BASE if arrived else MissionStatus.RTB_FAILED
        result = {
            'status': final,
            'scanned': [],
            'skipped': skipped,
            'returned_to_start': returned_to_start,
        }
        if not self._db.missions.save_mission_result(mission_id, robot_id, final, result):
            return f'Місію {mission_id} робоплатформи {robot_id} не знайдено'
        now_ms = _now_ms()
        if arrived:
            self._db.logs.add_log(robot_id, 'Робоплатформа дісталась стоянки', now_ms)
        else:
            details = '; '.join(f'{node} ({reason})' for node, reason in skipped.items())
            self._db.logs.add_log(
                robot_id, f'Робоплатформа не дісталась стоянки: {details or 'причина невідома'}', now_ms, 'ERROR'
            )
        return None

    def save_diagnoses(self, robot_id: str, records: list[DiagnosisRecord]) -> int:
        inserted = self._db.diagnoses.save_diagnoses(records)
        self._db.logs.add_log(robot_id, f'Отримано результатів огляду: {len(records)}', _now_ms())
        return inserted

    def fleet_poses(self, except_robot: str) -> list[TelemetrySnapshot]:
        now_ms = _now_ms()
        return [
            r
            for r in self._db.robots.list_robots()
            if r.robot_id != except_robot and now_ms - r.timestamp_ms <= POSE_MAX_AGE_MS
        ]

    def on_telemetry(self, snapshot: TelemetrySnapshot, active_ids: set[str]) -> greenhouse_pb2.ControlCommand:
        now_ms = _now_ms()
        robot_id = snapshot.robot_id
        self._db.robots.upsert_robot_telemetry(snapshot)

        self._close_orphaned_missions(robot_id, active_ids, now_ms)
        self._aisles.touch(robot_id)
        if not active_ids:
            self._aisles.release_all(robot_id)

        rtb = self._db.missions.consume_return_to_base_request(robot_id)
        if rtb:
            rtb_id, rtb_node = rtb
            self._db.logs.add_log(robot_id, f'Робоплатформа отримала команду їхати на стоянку ({rtb_node})', now_ms)
            self._note_pushed(rtb_id, now_ms)
            return return_to_base_command(rtb_node, now_ms, 'Return to base by operator', rtb_id)

        if snapshot.battery_level < self._low_battery_threshold:
            base_node = self._db.robots.get_robot_base_node(robot_id)
            return return_to_base_command(base_node, now_ms, 'Low battery')

        if active_ids:
            return heartbeat_command(now_ms)
        stale = self._db.missions.cancel_stale_assigned(robot_id, now_ms - MISSION_MAX_QUEUE_MS)
        if stale:
            self._db.logs.add_log(
                robot_id,
                f'Скасовано завдань, що чекали запуску понад {MISSION_MAX_QUEUE_MS // 60_000} хв: {stale}',
                now_ms,
                'WARN',
            )
        pending = self._db.missions.get_pending_mission(robot_id)
        if pending:
            mission_id, targets = pending
            self._db.missions.update_mission_status(mission_id, MissionStatus.RUNNING)
            self._note_pushed(mission_id, now_ms)
            self._db.logs.add_log(robot_id, 'Робоплатформа почала обхід', now_ms)
            return start_mission_command(mission_id, targets, now_ms)
        return heartbeat_command(now_ms)

    def _close_orphaned_missions(self, robot_id: str, active_ids: set[str], now_ms: int) -> None:
        orphaned = []
        for mission_id in self._db.missions.list_in_progress_missions(robot_id):
            if mission_id in active_ids:
                continue
            with self._pushed_lock:
                pushed_at = self._pushed_at.get(mission_id, 0)
            if now_ms - pushed_at < MISSION_ACK_GRACE_MS:
                continue
            orphaned.append(mission_id)
        if not orphaned:
            return
        closed = self._db.missions.mark_missions_interrupted(orphaned)
        self._forget_pushed(orphaned)
        if closed:
            self._db.logs.add_log(
                robot_id,
                'Завдання перервано: робоплатформа його більше не виконує',
                now_ms,
                'WARN',
            )
