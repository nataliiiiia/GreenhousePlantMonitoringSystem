from __future__ import annotations

from pathlib import Path

from greenhouse.config import CONFIG
from greenhouse.domain.models import DiagnosisRecord

from .sqlite import boxes_to_json, connect, normalize_image_path, parse_boxes


class RobotBufferRepository:

    def __init__(self, robot_id: str, db_path: Path | None = None) -> None:
        self.robot_id = robot_id
        self.db_path = db_path or CONFIG.paths.buffer_db_path(robot_id)

    def init_schema(self) -> None:
        with connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_diagnoses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plant_id TEXT NOT NULL,
                    timestamp_ms INTEGER NOT NULL,
                    disease_class TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    image_path TEXT,
                    detections_json TEXT
                )
                """
            )

    def add(self, record: DiagnosisRecord) -> int:
        with connect(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO pending_diagnoses
                (plant_id, timestamp_ms, disease_class, confidence, image_path, detections_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.plant_id,
                    int(record.timestamp_ms),
                    record.disease_class,
                    float(record.confidence),
                    normalize_image_path(record.image_path),
                    boxes_to_json(record.detections),
                ),
            )
            return int(cursor.lastrowid or 0)

    def fetch_all(self) -> list[tuple[int, DiagnosisRecord]]:
        if not self.db_path.exists():
            return []

        with connect(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, plant_id, timestamp_ms, disease_class,
                       confidence, image_path, detections_json
                FROM pending_diagnoses
                ORDER BY id ASC
                """
            ).fetchall()

        result: list[tuple[int, DiagnosisRecord]] = []
        for row in rows:
            rec = DiagnosisRecord(
                robot_id=self.robot_id,
                plant_id=str(row[1]),
                timestamp_ms=int(row[2]),
                disease_class=str(row[3]),
                confidence=float(row[4]),
                image_path=normalize_image_path(str(row[5] or '')),
                detections=parse_boxes(row[6]),
                source=self.db_path.stem,
            )
            result.append((int(row[0]), rec))
        return result

    def delete_by_ids(self, record_ids: list[int]) -> None:
        if not record_ids:
            return
        placeholders = ','.join('?' for _ in record_ids)
        with connect(self.db_path) as conn:
            conn.execute(
                f'DELETE FROM pending_diagnoses WHERE id IN ({placeholders})',
                record_ids,
            )
