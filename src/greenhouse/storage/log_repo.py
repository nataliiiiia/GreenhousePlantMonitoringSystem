from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .server_db import ServerDatabase


class EventLogRepository:
    def __init__(self, db: ServerDatabase) -> None:
        self._db = db

    def add_log(self, robot_id: str, message: str, timestamp_ms: int, level: str = 'INFO') -> None:
        with self._db.connect() as conn:
            conn.execute(
                'INSERT INTO mission_logs (robot_id, level, message, timestamp_ms) VALUES (?, ?, ?, ?)',
                (robot_id, level, message, timestamp_ms),
            )

    def list_logs(self, limit: int = 40) -> list[dict]:
        if not self._db.exists():
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                'SELECT robot_id, level, message, timestamp_ms FROM mission_logs ORDER BY id DESC LIMIT ?',
                (limit,),
            ).fetchall()
        return [
            {'robot_id': r[0], 'level': r[1], 'message': r[2], 'timestamp_ms': int(r[3])}
            for r in rows
        ]
