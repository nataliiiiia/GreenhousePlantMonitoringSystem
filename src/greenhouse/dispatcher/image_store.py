from __future__ import annotations

import logging
from pathlib import Path

from greenhouse.config import CONFIG, PROJECT_ROOT
from greenhouse.security import safe_image_path

logger = logging.getLogger(__name__)


class ImageStore:
    def __init__(self, captures_dir: Path | None = None, max_bytes: int = CONFIG.grpc.max_image_bytes) -> None:
        self._dir = captures_dir or CONFIG.paths.captures_dir
        self._max_bytes = max_bytes

    def save(self, robot_id: str, plant_id: str, timestamp_ms: int, data: bytes) -> str:
        if len(data) > self._max_bytes or not data.startswith(b'\xff\xd8'):
            logger.warning('[%s] Відкинуто знімок %s: не JPEG або завеликий', robot_id, plant_id)
            return ''
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f'{robot_id}_{plant_id}_{int(timestamp_ms)}.jpg'
        tmp = path.with_suffix('.part')
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError:
            logger.exception('[%s] Не вдалось зберегти знімок %s', robot_id, path.name)
            return ''
        try:
            return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    def accepts_path(self, raw_path: str) -> bool:
        return safe_image_path(raw_path, self._dir) is not None
