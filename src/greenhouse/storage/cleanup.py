from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from greenhouse.config import CONFIG
from greenhouse.domain.models import ACTIVE_MISSION_STATUSES
from greenhouse.security import IMAGE_SUFFIXES, safe_image_path

from .log_repo import EventLogRepository
from .sqlite import connect as _connect
from .sqlite import has_table as _has_table

logger = logging.getLogger(__name__)

RETENTION_KEY = 'retention_days'
DAY_MS = 24 * 60 * 60 * 1000

KIND_DIAGNOSES = 'diagnoses'
KIND_LOGS = 'logs'
KIND_MISSIONS = 'missions'
ALL_KINDS = frozenset({KIND_DIAGNOSES, KIND_LOGS, KIND_MISSIONS})


@dataclass
class CleanupResult:
    diagnoses: int = 0
    images: int = 0
    image_bytes: int = 0
    logs: int = 0
    missions: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.diagnoses + self.images + self.logs + self.missions


@dataclass
class StorageUsage:
    diagnoses: int = 0
    images: int = 0
    image_bytes: int = 0
    logs: int = 0
    missions: int = 0
    oldest_ms: int | None = None


def _range_sql(column: str, from_ms: int | None, to_ms: int | None) -> tuple[str, list[int]]:
    parts, args = [], []
    if from_ms is not None:
        parts.append(f'{column} >= ?')
        args.append(int(from_ms))
    if to_ms is not None:
        parts.append(f'{column} < ?')
        args.append(int(to_ms))
    return (' AND '.join(parts) or '1=1'), args


def _image_files(captures_dir: Path) -> list[Path]:
    if not captures_dir.exists():
        return []
    return [p for p in captures_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]


class DataCleaner:
    def __init__(
        self,
        server_db_path: Path | None = None,
        buffers_dir: Path | None = None,
        captures_dir: Path | None = None,
        agent_captures_dir: Path | None = None,
    ) -> None:
        self.server_db_path = server_db_path or CONFIG.paths.server_db_path
        self.buffers_dir = buffers_dir or CONFIG.paths.buffers_dir
        self.captures_dir = captures_dir or CONFIG.paths.captures_dir
        self.agent_captures_dir = agent_captures_dir or self.buffers_dir / 'captures'

    def _all_images(self) -> list[Path]:
        return _image_files(self.captures_dir) + _image_files(self.agent_captures_dir)

    def _ensure_settings(self, conn: sqlite3.Connection) -> None:
        conn.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')

    def get_retention_days(self) -> int:
        if not self.server_db_path.exists():
            return 0
        with _connect(self.server_db_path) as conn:
            self._ensure_settings(conn)
            row = conn.execute('SELECT value FROM settings WHERE key = ?', (RETENTION_KEY,)).fetchone()
        try:
            return max(0, int(row[0])) if row else 0
        except (TypeError, ValueError):
            return 0

    def set_retention_days(self, days: int) -> None:
        with _connect(self.server_db_path) as conn:
            self._ensure_settings(conn)
            conn.execute(
                'INSERT INTO settings (key, value) VALUES (?, ?) '
                'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                (RETENTION_KEY, str(max(0, int(days)))),
            )

    def usage(self) -> StorageUsage:
        usage = StorageUsage()
        oldest: list[int] = []
        if self.server_db_path.exists():
            with _connect(self.server_db_path) as conn:
                for table, attr, col in (
                    ('diagnoses', 'diagnoses', 'timestamp_ms'),
                    ('mission_logs', 'logs', 'timestamp_ms'),
                    ('missions', 'missions', 'created_at_ms'),
                ):
                    if _has_table(conn, table):
                        count, first = conn.execute(f'SELECT COUNT(*), MIN({col}) FROM {table}').fetchone()
                        setattr(usage, attr, int(count))
                        if first is not None:
                            oldest.append(int(first))
        for buf in self._buffer_paths():
            with _connect(buf) as conn:
                if _has_table(conn, 'pending_diagnoses'):
                    count, first = conn.execute(
                        'SELECT COUNT(*), MIN(timestamp_ms) FROM pending_diagnoses'
                    ).fetchone()
                    usage.diagnoses += int(count)
                    if first is not None:
                        oldest.append(int(first))
        for img in self._all_images():
            usage.images += 1
            usage.image_bytes += img.stat().st_size
        usage.oldest_ms = min(oldest) if oldest else None
        return usage

    def _buffer_paths(self) -> list[Path]:
        if not self.buffers_dir.exists():
            return []
        return sorted(self.buffers_dir.glob('*_buffer.db'))

    def cleanup(
        self,
        from_ms: int | None = None,
        to_ms: int | None = None,
        kinds: frozenset[str] | set[str] = ALL_KINDS,
        dry_run: bool = False,
    ) -> CleanupResult:
        
        result = CleanupResult()
        doomed_images: set[Path] = set()
        kept_images: set[Path] = set()

        if self.server_db_path.exists():
            with _connect(self.server_db_path) as conn:
                if KIND_DIAGNOSES in kinds and _has_table(conn, 'diagnoses'):
                    self._cleanup_table(
                        conn, 'diagnoses', 'timestamp_ms', from_ms, to_ms, dry_run, result, doomed_images, kept_images
                    )
                if KIND_LOGS in kinds and _has_table(conn, 'mission_logs'):
                    where, args = _range_sql('timestamp_ms', from_ms, to_ms)
                    result.logs = self._delete(conn, 'mission_logs', where, args, dry_run)
                if KIND_MISSIONS in kinds and _has_table(conn, 'missions'):
                    where, args = _range_sql('created_at_ms', from_ms, to_ms)
                    placeholders = ','.join('?' for _ in ACTIVE_MISSION_STATUSES)
                    where += f' AND status NOT IN ({placeholders})'
                    result.missions = self._delete(conn, 'missions', where, args + list(ACTIVE_MISSION_STATUSES), dry_run)

        if KIND_DIAGNOSES in kinds:
            for buf in self._buffer_paths():
                try:
                    with _connect(buf) as conn:
                        if _has_table(conn, 'pending_diagnoses'):
                            self._cleanup_table(
                                conn, 'pending_diagnoses', 'timestamp_ms', from_ms, to_ms,
                                dry_run, result, doomed_images, kept_images,
                            )
                except sqlite3.Error as exc:
                    result.errors.append(f'Буфер {buf.name}: {exc}')

            for img in self._all_images():
                resolved = img.resolve()
                if resolved in kept_images or resolved in doomed_images:
                    continue
                mtime_ms = int(img.stat().st_mtime * 1000)
                if (from_ms is None or mtime_ms >= from_ms) and (to_ms is None or mtime_ms < to_ms):
                    doomed_images.add(resolved)

            for img in doomed_images - kept_images:
                if not img.exists():
                    continue
                size = img.stat().st_size
                if not dry_run:
                    try:
                        img.unlink()
                    except OSError as exc:
                        result.errors.append(f'Не вдалося видалити {img.name}: {exc}')
                        continue
                result.images += 1
                result.image_bytes += size
        return result

    @staticmethod
    def _delete(conn: sqlite3.Connection, table: str, where: str, args: list, dry_run: bool) -> int:
        if dry_run:
            return int(conn.execute(f'SELECT COUNT(*) FROM {table} WHERE {where}', args).fetchone()[0])
        return conn.execute(f'DELETE FROM {table} WHERE {where}', args).rowcount

    def _cleanup_table(
        self,
        conn: sqlite3.Connection,
        table: str,
        column: str,
        from_ms: int | None,
        to_ms: int | None,
        dry_run: bool,
        result: CleanupResult,
        doomed_images: set[Path],
        kept_images: set[Path],
    ) -> None:
        where, args = _range_sql(column, from_ms, to_ms)

        def _image(raw) -> Path | None:
            return safe_image_path(str(raw or ''), self.captures_dir) or safe_image_path(
                str(raw or ''), self.agent_captures_dir
            )

        for (raw,) in conn.execute(f'SELECT image_path FROM {table} WHERE {where}', args):
            path = _image(raw)
            if path is not None:
                doomed_images.add(path)
        for (raw,) in conn.execute(f'SELECT image_path FROM {table} WHERE NOT ({where})', args):
            path = _image(raw)
            if path is not None:
                kept_images.add(path)
        result.diagnoses += self._delete(conn, table, where, args, dry_run)

    def apply_retention(self, now_ms: int | None = None) -> CleanupResult | None:
        days = self.get_retention_days()
        if days <= 0:
            return None
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        return self.cleanup(to_ms=now_ms - days * DAY_MS)


def start_retention_worker(
    cleaner: DataCleaner,
    event_log: EventLogRepository,
    interval_sec: float = 3600.0,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    stop_event = stop_event or threading.Event()

    def _loop() -> None:
        while not stop_event.is_set():
            try:
                res = cleaner.apply_retention()
                if res is not None and res.total:
                    days = cleaner.get_retention_days()
                    event_log.add_log(
                        'system',
                        f'Автоочищення: видалено дані, старші за {days} дн. '
                        f'(оглядів: {res.diagnoses}, фото: {res.images}, подій: {res.logs}, '
                        f'завдань: {res.missions})',
                        int(time.time() * 1000),
                    )
                    logger.info('Автоочищення: %s', res)
            except Exception:
                logger.exception('Помилка автоочищення даних')
            stop_event.wait(interval_sec)

    thread = threading.Thread(target=_loop, name='retention-cleanup', daemon=True)
    thread.start()
    return thread
