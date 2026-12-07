from __future__ import annotations

import json
from typing import TYPE_CHECKING

from greenhouse.domain.models import (
    ACTIVE_MISSION_STATUSES,
    IN_PROGRESS_MISSION_STATUSES,
    MissionStatus as S,
)

if TYPE_CHECKING:
    from .server_db import ServerDatabase


def _placeholders(values) -> str:
    return ','.join('?' for _ in values)


class MissionRepository:
    def __init__(self, db: ServerDatabase) -> None:
        self._db = db

    def save_mission(
        self,
        mission_id: str,
        robot_id: str,
        target_node_ids: list[str],
        priority: int,
        created_at_ms: int,
    ) -> None:
        with self._db.connect() as conn:
            conn.execute(
                'UPDATE missions SET status = ? WHERE robot_id = ? AND status = ?',
                (S.CANCELLED, robot_id, S.ASSIGNED),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO missions
                (mission_id, robot_id, target_nodes_json, priority, status, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mission_id, robot_id, json.dumps(target_node_ids), priority, S.ASSIGNED, created_at_ms),
            )

    def get_pending_mission(self, robot_id: str) -> tuple[str, list[str]] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT mission_id, target_nodes_json FROM missions
                WHERE robot_id = ? AND status = ?
                ORDER BY created_at_ms DESC LIMIT 1
                """,
                (robot_id, S.ASSIGNED),
            ).fetchone()
        if not row:
            return None
        return str(row[0]), list(json.loads(row[1]))

    def reset_missions_on_startup(self) -> dict[str, int]:
        queued = (S.ASSIGNED, S.RTB_REQUESTED)
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT robot_id, COUNT(*) FROM missions
                WHERE status IN ({_placeholders(ACTIVE_MISSION_STATUSES)})
                GROUP BY robot_id
                """,
                ACTIVE_MISSION_STATUSES,
            ).fetchall()
            conn.execute(
                f'UPDATE missions SET status = ? WHERE status IN ({_placeholders(queued)})',
                (S.CANCELLED, *queued),
            )
            conn.execute(
                f'UPDATE missions SET status = ? WHERE status IN ({_placeholders(IN_PROGRESS_MISSION_STATUSES)})',
                (S.INTERRUPTED, *IN_PROGRESS_MISSION_STATUSES),
            )
        return {str(r[0]): int(r[1]) for r in rows}

    def cancel_stale_assigned(self, robot_id: str, older_than_ms: int) -> int:
        with self._db.connect() as conn:
            cur = conn.execute(
                'UPDATE missions SET status = ? WHERE robot_id = ? AND status = ? AND created_at_ms < ?',
                (S.CANCELLED, robot_id, S.ASSIGNED, older_than_ms),
            )
            return cur.rowcount

    def update_mission_status(self, mission_id: str, status: str) -> None:
        with self._db.connect() as conn:
            conn.execute('UPDATE missions SET status = ? WHERE mission_id = ?', (status, mission_id))

    def mark_robot_stopped(self, robot_id: str) -> int:
        with self._db.connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE missions SET status = ?
                WHERE robot_id = ? AND status IN ({_placeholders(ACTIVE_MISSION_STATUSES)})
                """,
                (S.STOPPED, robot_id, *ACTIVE_MISSION_STATUSES),
            )
            return cur.rowcount

    def list_in_progress_missions(self, robot_id: str) -> list[str]:
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT mission_id FROM missions
                WHERE robot_id = ? AND status IN ({_placeholders(IN_PROGRESS_MISSION_STATUSES)})
                ORDER BY created_at_ms
                """,
                (robot_id, *IN_PROGRESS_MISSION_STATUSES),
            ).fetchall()
        return [str(r[0]) for r in rows]

    def mark_missions_interrupted(self, mission_ids: list[str]) -> int:
        if not mission_ids:
            return 0
        with self._db.connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE missions SET status = ?
                WHERE mission_id IN ({_placeholders(mission_ids)})
                  AND status IN ({_placeholders(IN_PROGRESS_MISSION_STATUSES)})
                """,
                (S.INTERRUPTED, *mission_ids, *IN_PROGRESS_MISSION_STATUSES),
            )
            return cur.rowcount

    def save_mission_result(self, mission_id: str, robot_id: str, status: str, result: dict) -> bool:
        with self._db.connect() as conn:
            cur = conn.execute(
                'UPDATE missions SET status = ?, result_json = ? WHERE mission_id = ? AND robot_id = ?',
                (status, json.dumps(result, ensure_ascii=False), mission_id, robot_id),
            )
            return cur.rowcount > 0

    def list_latest_missions(self) -> dict[str, dict]:
        if not self._db.exists():
            return {}
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT robot_id, mission_id, target_nodes_json, status, created_at_ms, result_json
                FROM missions ORDER BY created_at_ms DESC
                """
            ).fetchall()
        
        latest: dict[str, dict] = {}
        for r in rows:
            rid = str(r[0])
            status = str(r[3])
            current = latest.get(rid)
            if current is not None and (
                current['status'] in IN_PROGRESS_MISSION_STATUSES
                or status not in IN_PROGRESS_MISSION_STATUSES
            ):
                continue
            latest[rid] = {
                'mission_id': str(r[1]),
                'targets': json.loads(r[2]),
                'status': status,
                'created_at_ms': int(r[4]),
                'result': json.loads(r[5]) if r[5] else None,
            }
        return latest

    def request_return_to_base(self, robot_id: str, base_node_id: str, timestamp_ms: int) -> None:
        with self._db.connect() as conn:
            conn.execute(
                'UPDATE missions SET status = ? WHERE robot_id = ? AND status IN (?, ?)',
                (S.CANCELLED, robot_id, S.ASSIGNED, S.RUNNING),
            )
            conn.execute(
                """
                INSERT INTO missions (mission_id, robot_id, target_nodes_json, priority, status, created_at_ms)
                VALUES (?, ?, ?, 10, ?, ?)
                """,
                (
                    f'RTB:{robot_id}:{timestamp_ms}',
                    robot_id,
                    json.dumps([base_node_id]),
                    S.RTB_REQUESTED,
                    timestamp_ms,
                ),
            )

    def consume_return_to_base_request(self, robot_id: str) -> tuple[str, str] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT mission_id, target_nodes_json FROM missions
                WHERE robot_id = ? AND status = ?
                ORDER BY created_at_ms DESC LIMIT 1
                """,
                (robot_id, S.RTB_REQUESTED),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                'UPDATE missions SET status = ? WHERE mission_id = ?',
                (S.RETURNING_TO_BASE, row[0]),
            )
            targets = json.loads(row[1])
            return str(row[0]), (str(targets[0]) if targets else 'Base')
