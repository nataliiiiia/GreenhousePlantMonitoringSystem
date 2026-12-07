from __future__ import annotations

import re
from pathlib import Path

from greenhouse.config import CONFIG, PROJECT_ROOT

_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_MISSION_ID_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
IMAGE_SUFFIXES = frozenset({'.jpg', '.jpeg', '.png'})
ID_RULE = "лише латинські літери, цифри, '_' і '-', до 64 символів"


def is_valid_id(value: str) -> bool:
    return bool(_ID_RE.fullmatch(value or ''))


def is_valid_mission_id(value: str) -> bool:
    return bool(_MISSION_ID_RE.fullmatch(value or ''))


def require_valid_id(value: str, what: str = 'ID') -> str:
    if not is_valid_id(value):
        raise ValueError(f'Некоректний {what} {value!r}: {ID_RULE}.')
    return value


def safe_image_path(raw_path: str, captures_dir: Path | None = None) -> Path | None:
    if not raw_path:
        return None
    root = (captures_dir or CONFIG.paths.captures_dir).resolve()
    path = Path(raw_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        return None
    if resolved.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    if not resolved.is_relative_to(root):
        return None
    return resolved
