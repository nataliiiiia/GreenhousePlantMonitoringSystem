from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from greenhouse.config import CONFIG

from .diagnosis_repo import DiagnosisRepository
from .log_repo import EventLogRepository
from .mission_repo import MissionRepository
from .robot_repo import RobotRepository
from .sqlite import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS robots (
    robot_id TEXT PRIMARY KEY,
    x REAL,
    y REAL,
    theta REAL,
    battery_level REAL,
    cv_status INTEGER,
    wifi_signal_dbm INTEGER,
    updated_at_ms INTEGER
);

CREATE TABLE IF NOT EXISTS missions (
    mission_id TEXT PRIMARY KEY,
    robot_id TEXT NOT NULL,
    target_nodes_json TEXT NOT NULL,
    priority INTEGER DEFAULT 1,
    status TEXT DEFAULT 'ASSIGNED',
    created_at_ms INTEGER
);

CREATE TABLE IF NOT EXISTS diagnoses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    robot_id TEXT NOT NULL,
    plant_id TEXT NOT NULL,
    disease_class TEXT NOT NULL,
    confidence REAL NOT NULL,
    image_path TEXT,
    detections_json TEXT,
    timestamp_ms INTEGER NOT NULL,
    UNIQUE(robot_id, plant_id, timestamp_ms)
);

CREATE TABLE IF NOT EXISTS mission_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    robot_id TEXT NOT NULL,
    level TEXT DEFAULT 'INFO',
    message TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS robot_configs (
    robot_id TEXT PRIMARY KEY,
    base_node_id TEXT NOT NULL DEFAULT 'Base',
    updated_at_ms INTEGER NOT NULL
);
"""


class ServerDatabase:

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or CONFIG.paths.server_db_path
        self.robots = RobotRepository(self)
        self.missions = MissionRepository(self)
        self.diagnoses = DiagnosisRepository(self)
        self.logs = EventLogRepository(self)

    def exists(self) -> bool:
        return self.db_path.exists()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with connect(self.db_path) as conn:
            yield conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(_SCHEMA)
            mission_cols = {row[1] for row in conn.execute("PRAGMA table_info(missions)")}
            if "result_json" not in mission_cols:
                conn.execute("ALTER TABLE missions ADD COLUMN result_json TEXT")
