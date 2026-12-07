from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from greenhouse.config import CONFIG
from greenhouse.domain.models import BoundingBox


@contextmanager
def connect(
    db_path: Path,
    timeout: float = CONFIG.db.sqlite_timeout_sec,
    wal_mode: bool = CONFIG.db.wal_mode,
) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=timeout)
    try:
        conn.execute(f'PRAGMA busy_timeout = {int(timeout * 1000)};')
        if wal_mode:
            conn.execute('PRAGMA journal_mode = WAL;')
        with conn:
            yield conn
    finally:
        conn.close()


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def normalize_image_path(image_path: str) -> str:
    if not image_path:
        return ''
    return image_path.replace('\\', '/')


def boxes_to_json(boxes) -> str:
    return json.dumps([b.to_dict() for b in boxes])


def parse_boxes(detections_json: str | None) -> tuple[BoundingBox, ...]:
    if not detections_json:
        return ()
    try:
        raw_boxes = json.loads(detections_json)
        return tuple(BoundingBox.from_dict(b) for b in raw_boxes if isinstance(b, dict))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return ()
