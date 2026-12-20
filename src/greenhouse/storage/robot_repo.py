from __future__ import annotations

from typing import TYPE_CHECKING

from greenhouse.domain.models import ACTIVE_MISSION_STATUSES, MissionStatus, TelemetrySnapshot

if TYPE_CHECKING:
    from .server_db import ServerDatabase


class RobotRepository:
    def __init__(self, db: ServerDatabase) -> None:
        self._db = db

    def upsert_robot_telemetry(self, snapshot: TelemetrySnapshot) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO robots
                (robot_id, x, y, theta, battery_level, cv_status, wifi_signal_dbm, updated_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.robot_id,
                    snapshot.x,
                    snapshot.y,
                    snapshot.theta,
                    snapshot.battery_level,
                    snapshot.cv_status,
                    snapshot.wifi_signal_dbm,
                    snapshot.timestamp_ms,
                ),
            )

    def list_robots(self) -> list[TelemetrySnapshot]:
        if not self._db.exists():
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT robot_id, x, y, theta, battery_level,
                       cv_status, wifi_signal_dbm, updated_at_ms
                FROM robots
                """
            ).fetchall()
        return [
            TelemetrySnapshot(
                robot_id=str(r[0]),
                x=float(r[1]),
                y=float(r[2]),
                theta=float(r[3]),
                battery_level=float(r[4]),
                cv_status=int(r[5]),
                wifi_signal_dbm=int(r[6]),
                timestamp_ms=int(r[7]),
            )
            for r in rows
        ]

    def upsert_robot_config(self, robot_id: str, base_node_id: str, updated_at_ms: int) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO robot_configs (robot_id, base_node_id, updated_at_ms)
                VALUES (?, ?, ?)
                ON CONFLICT(robot_id) DO UPDATE SET
                    base_node_id = excluded.base_node_id,
                    updated_at_ms = excluded.updated_at_ms
                """,
                (robot_id, base_node_id, updated_at_ms),
            )

    def delete_robot(self, robot_id: str) -> None:
        statuses = tuple(ACTIVE_MISSION_STATUSES)
        with self._db.connect() as conn:
            conn.execute('DELETE FROM robot_configs WHERE robot_id = ?', (robot_id,))
            conn.execute('DELETE FROM robots WHERE robot_id = ?', (robot_id,))
            conn.execute(
                f"UPDATE missions SET status = ? WHERE robot_id = ? AND status IN ({', '.join('?' for _ in statuses)})",
                (MissionStatus.CANCELLED, robot_id, *statuses),
            )

    def list_robot_configs(self) -> dict[str, str]:
        if not self._db.exists():
            return {}
        with self._db.connect() as conn:
            rows = conn.execute(
                'SELECT robot_id, base_node_id FROM robot_configs ORDER BY robot_id'
            ).fetchall()
        return {str(r[0]): str(r[1]) for r in rows}

    def get_robot_base_node(self, robot_id: str, default: str = 'Base') -> str:
        if not self._db.exists():
            return default
        with self._db.connect() as conn:
            row = conn.execute(
                'SELECT base_node_id FROM robot_configs WHERE robot_id = ?',
                (robot_id,),
            ).fetchone()
        return str(row[0]) if row else default
