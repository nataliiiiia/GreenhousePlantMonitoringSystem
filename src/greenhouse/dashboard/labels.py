from __future__ import annotations

import re
import time
from datetime import datetime

from greenhouse.config import CONFIG

ONLINE_TIMEOUT_MS = 5000

MISSION_STATUS_LABELS: dict[str, str] = {
    'ASSIGNED': 'Очікує запуску',
    'RUNNING': 'Оглядає рослини',
    'COMPLETED': 'Обхід завершено',
    'PARTIAL': 'Завершено частково',
    'FAILED': 'Обхід не вдався',
    'STOPPED': 'Зупинено оператором',
    'CANCELLED': 'Скасовано',
    'RTB_REQUESTED': 'Їде на базу',
    'RETURNING_TO_BASE': 'Їде на базу',
    'AT_BASE': 'На стоянці',
    'RTB_FAILED': 'Не доїхав до стоянки',
    'INTERRUPTED': 'Перервано',
}
IDLE_LABEL = 'Вільний'

NODE_TYPE_LABELS: dict[str, str] = {
    'base': 'Місце стоянки робота',
    'waypoint': 'Точка маршруту',
    'plant': 'Рослина',
}

LOG_LEVEL_LABELS: dict[str, str] = {
    'INFO': 'Подія',
    'WARN': 'Увага',
    'ERROR': 'Помилка',
}

_PLANT_RE = re.compile(r'\bplant_(\d+)_(\d+)\b')
_ROBOT_BASE_RE = re.compile(r'\brobot_(\d+)_base\b')
_MAIN_BASE_RE = re.compile(r'\bBase\b')


def mission_status_label(status: str | None) -> str:
    if not status:
        return IDLE_LABEL
    return MISSION_STATUS_LABELS.get(status, status)


def node_type_label(node_type: str) -> str:
    return NODE_TYPE_LABELS.get(node_type, node_type)


def node_label(node_id: str | None) -> str:
    if not node_id:
        return '—'
    if m := _PLANT_RE.fullmatch(node_id):
        return f'Ряд {m.group(1)}, кущ {int(m.group(2)) + 1}'
    if m := _ROBOT_BASE_RE.fullmatch(node_id):
        return f'Стоянка робота {m.group(1)}'
    if node_id == 'Base':
        return 'Головна стоянка'
    return node_id


def humanize(text: str) -> str:
    text = _PLANT_RE.sub(lambda m: node_label(m.group(0)), text)
    text = _ROBOT_BASE_RE.sub(lambda m: node_label(m.group(0)), text)
    return _MAIN_BASE_RE.sub('Головна стоянка', text)


def is_online(timestamp_ms: int | None, now_ms: int | None = None) -> bool:
    if timestamp_ms is None:
        return False
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return (now_ms - timestamp_ms) < ONLINE_TIMEOUT_MS


def connection_label(online: bool) -> str:
    return "На зв'язку" if online else "Немає зв'язку"


def time_ago(timestamp_ms: int | None, now_ms: int | None = None) -> str:
    if timestamp_ms is None:
        return 'ніколи'
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    seconds = max(0, (now_ms - int(timestamp_ms)) // 1000)
    if seconds < 60:
        return 'щойно'
    minutes = seconds // 60
    if minutes < 60:
        return f'{minutes} хв тому'
    hours = minutes // 60
    if hours < 24:
        return f'{hours} год тому'
    return f'{hours // 24} дн тому'


def local_time(timestamp_ms: int | None, fmt: str = '%H:%M:%S') -> str:
    if timestamp_ms is None:
        return '—'
    try:
        return datetime.fromtimestamp(int(timestamp_ms) / 1000).strftime(fmt)
    except (TypeError, ValueError, OSError, OverflowError):
        return '—'


def log_level_label(level: str | None) -> str:
    return LOG_LEVEL_LABELS.get((level or '').upper(), level or '')


_LEGACY_CLEAN_LABELS = {'healthy'}


def is_no_disease(disease_class: str) -> bool:
    lowered = disease_class.lower()
    return lowered == CONFIG.vision.no_detection_label.lower() or lowered in _LEGACY_CLEAN_LABELS


def diagnosis_kind(disease_class: str | None) -> str:
    if not disease_class:
        return 'not_scanned'
    if is_no_disease(disease_class):
        return 'no_disease'
    return 'disease'


def diagnosis_label(disease_class: str | None) -> str:
    kind = diagnosis_kind(disease_class)
    if kind == 'not_scanned':
        return 'Ще не оглянуто'
    if kind == 'no_disease':
        return 'Хвороб не виявлено'
    return str(disease_class)
