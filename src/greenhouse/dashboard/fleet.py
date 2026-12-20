from __future__ import annotations

import time
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from greenhouse.dispatcher_client import OperatorClient
from greenhouse.config import CONFIG
from greenhouse.dashboard.labels import diagnosis_kind, humanize, is_online, node_label, time_ago
from greenhouse.dashboard.process_manager import AgentProcessManager
from greenhouse.domain.graph_ops import find_unreachable_plants, partition_plants
from greenhouse.domain.models import GreenhouseGraph, TelemetrySnapshot
from greenhouse.security import is_valid_id
from greenhouse.storage import ServerDatabase

ACTIVE_STATUSES = {'ASSIGNED', 'RUNNING', 'RTB_REQUESTED', 'RETURNING_TO_BASE'}
_MESSAGES_KEY = 'robot_action_messages'
_MESSAGE_TTL_MS = 60_000


@st.cache_resource
def get_process_manager() -> AgentProcessManager:
    return AgentProcessManager()


@dataclass(frozen=True)
class RobotState:
    robot_id: str
    telemetry: TelemetrySnapshot | None
    online: bool
    mission: dict | None
    base_node: str
    process_running: bool

    @property
    def status(self) -> str | None:
        return self.mission['status'] if self.mission else None

    @property
    def busy(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def skipped(self) -> dict[str, str]:
        result = (self.mission or {}).get('result') or {}
        return dict(result.get('skipped') or {})

    @property
    def returned_to_start(self) -> bool:
        result = (self.mission or {}).get('result') or {}
        return bool(result.get('returned_to_start', True))


def load_fleet(db_repo: ServerDatabase, proc_mgr: AgentProcessManager) -> list[RobotState]:
    telemetry = {r.robot_id: r for r in db_repo.robots.list_robots()}
    configs = db_repo.robots.list_robot_configs()
    missions = db_repo.missions.list_latest_missions()
    custom: list[str] = st.session_state.get('custom_robots', [])
    defaults = () if (telemetry or configs) else CONFIG.fleet.default_robots
    ids = (
        set(defaults)
        | set(telemetry)
        | set(configs)
        | set(proc_mgr.running_robots())
        | set(custom)
    )

    now_ms = int(time.time() * 1000)
    fleet = []
    for rid in sorted(r for r in ids if is_valid_id(r)):
        tel = telemetry.get(rid)
        fleet.append(
            RobotState(
                robot_id=rid,
                telemetry=tel,
                online=is_online(tel.timestamp_ms if tel else None, now_ms),
                mission=missions.get(rid),
                base_node=configs.get(rid, 'Base'),
                process_running=proc_mgr.is_running(rid),
            )
        )
    return fleet

def remember(robot_id: str, level: str, text: str) -> None:
    msgs = st.session_state.setdefault(_MESSAGES_KEY, {})
    msgs[robot_id] = (level, text, int(time.time() * 1000))


def recent_message(robot_id: str) -> tuple[str, str] | None:
    msg = st.session_state.get(_MESSAGES_KEY, {}).get(robot_id)
    if not msg:
        return None
    level, text, ts = msg
    if int(time.time() * 1000) - ts > _MESSAGE_TTL_MS:
        return None
    return level, text

def start_inspection(
    graph: GreenhouseGraph,
    robot_ids: list[str],
    plants: list[str],
    proc_mgr: AgentProcessManager,
) -> None:
    if not plants:
        for rid in robot_ids:
            remember(rid, 'warning', 'Оберіть хоча б одну рослину для огляду.')
        return
    for rid in robot_ids:
        proc_mgr.start_daemon(rid)
    configs = ServerDatabase().robots.list_robot_configs()
    split = partition_plants(graph, plants, {rid: configs.get(rid, 'Base') for rid in robot_ids})
    client = OperatorClient(token=CONFIG.grpc.operator_token)
    try:
        for rid in robot_ids:
            subset = split.get(rid, [])
            if not subset:
                remember(
                    rid,
                    'info',
                    'Для даної робоплатформи нема окремого проходу: обрані рослини оглянуть інші робоплатформи.',
                )
                continue
            if client.assign_route(rid, subset):
                remember(rid, 'success', f'Отримано завдання на огляд рослин: {len(subset)}.')
            else:
                remember(rid, 'error', 'Не вдалось передати завдання. Перевірте, чи запущено сервер керування.')
    finally:
        client.close()


def send_home(robot_ids: list[str], proc_mgr: AgentProcessManager) -> None:
    for rid in robot_ids:
        proc_mgr.start_daemon(rid)
    client = OperatorClient(token=CONFIG.grpc.operator_token)
    try:
        for rid in robot_ids:
            accepted, delivered, text = client.return_to_base(rid)
            if delivered:
                remember(rid, 'success', f'{_sentence(humanize(text))}.')
            elif accepted:
                remember(rid, 'warning', f'{humanize(text)}.')
            else:
                remember(rid, 'error', f'Команду не передано. {humanize(text)}')
    finally:
        client.close()


def stop(robot_ids: list[str]) -> None:
    client = OperatorClient(token=CONFIG.grpc.operator_token)
    try:
        for rid in robot_ids:
            delivered, error = client.stop_robot(rid)
            if delivered:
                remember(rid, 'success', 'Зупинка.')
            else:
                remember(rid, 'error', f'Не вдалось зупинити. {error}')
    finally:
        client.close()


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass(frozen=True)
class AttentionItem:
    level: str
    text: str
    plant_id: str | None = None


def attention_items(
    graph: GreenhouseGraph,
    df_diag: pd.DataFrame,
    fleet: list[RobotState],
) -> list[AttentionItem]:
    items: list[AttentionItem] = []

    if not df_diag.empty:
        latest = df_diag.sort_values('timestamp_ms', ascending=False).groupby('plant_id', sort=False).head(1)
        for _, row in latest.iterrows():
            plant_id = str(row['plant_id'])
            if diagnosis_kind(str(row['disease_class'])) == 'disease' and plant_id in graph.nodes:
                items.append(
                    AttentionItem(
                        'error',
                        f'{node_label(plant_id)}: {row['disease_class']} '
                        f'(оглянуто {time_ago(int(row['timestamp_ms']))})',
                        plant_id,
                    )
                )

    for robot in fleet:
        if robot.busy and not robot.online:
            items.append(AttentionItem('warning', f"{robot.robot_id} має завдання, відсутній зв'язок"))
        tel = robot.telemetry
        if robot.online and tel and tel.battery_level < CONFIG.navigation.low_battery_threshold:
            items.append(AttentionItem('warning', f'{robot.robot_id}: низький заряд, {tel.battery_level:.0f}%.'))
        if not robot.busy:
            for plant_id, reason in robot.skipped.items():
                items.append(
                    AttentionItem(
                        'warning',
                        f'{node_label(plant_id)} пропущено під час останнього обходу '
                        f'{robot.robot_id}: {humanize(reason)}',
                        plant_id if plant_id in graph.nodes else None,
                    )
                )
            if robot.mission and robot.mission.get('result') and not robot.returned_to_start:
                items.append(AttentionItem('warning', f'{robot.robot_id} не змогла повернутися на місце старту.'))

    unreachable = find_unreachable_plants(graph)
    if unreachable:
        items.append(
            AttentionItem(
                'warning',
                'Робоплатформа не зможе доїхати до цих рослин: '
                f'{'; '.join(node_label(p) for p in unreachable)}. '
                'Перевірте проїзди у вкладці «Налаштування».',
            )
        )
    return items
