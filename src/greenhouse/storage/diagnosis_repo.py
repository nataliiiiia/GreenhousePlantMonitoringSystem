from __future__ import annotations

from typing import TYPE_CHECKING

from greenhouse.domain.models import DiagnosisRecord

from .sqlite import boxes_to_json, normalize_image_path, parse_boxes

if TYPE_CHECKING:
    from .server_db import ServerDatabase


class DiagnosisRepository:
    def __init__(self, db: ServerDatabase) -> None:
        self._db = db

    def save_diagnoses(self, records: list[DiagnosisRecord]) -> int:
        if not records:
            return 0
        rows = [
            (
                rec.robot_id,
                rec.plant_id,
                rec.disease_class,
                float(rec.confidence),
                normalize_image_path(rec.image_path),
                boxes_to_json(rec.detections),
                int(rec.timestamp_ms),
            )
            for rec in records
        ]
        with self._db.connect() as conn:
            cursor = conn.executemany(
                """
                INSERT OR IGNORE INTO diagnoses
                (robot_id, plant_id, disease_class, confidence, image_path, detections_json, timestamp_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            return cursor.rowcount if cursor.rowcount >= 0 else len(rows)

    def list_diagnoses(self) -> list[DiagnosisRecord]:
        if not self._db.exists():
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT robot_id, plant_id, timestamp_ms, disease_class,
                       confidence, image_path, detections_json
                FROM diagnoses
                ORDER BY timestamp_ms DESC
                """
            ).fetchall()
        return [
            DiagnosisRecord(
                robot_id=str(r[0]),
                plant_id=str(r[1]),
                timestamp_ms=int(r[2]),
                disease_class=str(r[3]),
                confidence=float(r[4]),
                image_path=normalize_image_path(str(r[5] or '')),
                detections=parse_boxes(r[6]),
                source='server_db',
            )
            for r in rows
        ]
