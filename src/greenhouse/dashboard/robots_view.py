from __future__ import annotations

import time
from collections import Counter

import pandas as pd
import streamlit as st

from greenhouse.dashboard import fleet as fleet_ops
from greenhouse.dashboard.fleet import RobotState, get_process_manager, load_fleet, recent_message
from greenhouse.dashboard.labels import (
    humanize,
    local_time,
    log_level_label,
    mission_status_label,
    node_label,
    time_ago,
)
from greenhouse.domain.models import GreenhouseGraph
from greenhouse.security import ID_RULE, is_valid_id
from greenhouse.storage import ServerDatabase

REFRESH_SEC = 3
PLANTS_KEY = 'inspection_plants'
ALL_PLANTS_KEY = 'inspection_all_plants'


def _connection_md(robot: RobotState) -> str:
    return ":green[На зв'язку]" if robot.online else ":gray[Немає зв'язку]"


def render_robot_card(robot: RobotState, graph: GreenhouseGraph | None = None, controls: bool = False) -> None:
    with st.container(border=True):
        head, conn = st.columns([1, 1])
        head.markdown(f'**{robot.robot_id}**')
        conn.markdown(_connection_md(robot))

        st.write(mission_status_label(robot.status))
        tel = robot.telemetry
        if tel is not None:
            st.progress(min(max(tel.battery_level / 100, 0.0), 1.0), text=f'Заряд {tel.battery_level:.0f}%')
            st.caption(f'Дані оновлено {time_ago(tel.timestamp_ms)}. Стоянка: {node_label(robot.base_node)}.')
        else:
            st.caption(f"Ще не виходив на зв'язок. Стоянка: {node_label(robot.base_node)}.")

        if robot.skipped and not robot.busy:
            st.caption(
                'Пропущено в останньому обході: '
                + '; '.join(f'{node_label(p)} ({humanize(r)})' for p, r in robot.skipped.items())
            )

        msg = recent_message(robot.robot_id)
        if msg:
            level, text = msg
            getattr(st, level, st.info)(text)

        if not controls or graph is None:
            return

        rid = robot.robot_id
        if st.button('Почати обхід', key=f'start_{rid}', type='primary', use_container_width=True):
            fleet_ops.start_inspection(graph, [rid], _selected_plants(graph), get_process_manager())
            st.rerun(scope='fragment')
        b2, b3 = st.columns(2)
        if b2.button('На стоянку', key=f'home_{rid}', use_container_width=True):
            fleet_ops.send_home([rid], get_process_manager())
            st.rerun(scope='fragment')
        if b3.button('Зупинити', key=f'stop_{rid}', use_container_width=True):
            fleet_ops.stop([rid])
            st.rerun(scope='fragment')

        proc_mgr = get_process_manager()
        if not proc_mgr.enabled:
            st.caption("Програма 'робоплатформи працює на його бортовому комп'ютері.")
        elif robot.process_running:
            c1, c2 = st.columns([2, 1])
            c1.caption('Програма робоплатформи запущена.')
            if c2.button('Вимкнути', key=f'off_{rid}', use_container_width=True):
                proc_mgr.stop_daemon(rid)
                st.rerun(scope='fragment')
        else:
            c1, c2 = st.columns([2, 1])
            c1.caption('Програма робоплатформи не запущена. Вона запуститься сама, коли Ви дасте команду.')
            if c2.button('Увімкнути', key=f'on_{rid}', use_container_width=True):
                proc_mgr.start_daemon(rid)
                st.rerun(scope='fragment')


def render_robot_cards(robots: list[RobotState], graph: GreenhouseGraph | None = None, controls: bool = False) -> None:
    if not robots:
        st.info("Ще немає жодної робоплатформи. Додайте її внизу вкладки «Робоплатформи».")
        return
    per_row = 3
    for start in range(0, len(robots), per_row):
        cols = st.columns(per_row)
        for col, robot in zip(cols, robots[start : start + per_row]):
            with col:
                render_robot_card(robot, graph, controls)


def _selected_plants(graph: GreenhouseGraph) -> list[str]:
    if st.session_state.get(ALL_PLANTS_KEY, True):
        return list(graph.plant_ids)
    return [p for p in st.session_state.get(PLANTS_KEY, []) if p in graph.nodes]


@st.fragment(run_every=REFRESH_SEC)
def _live_robots(graph: GreenhouseGraph) -> None:
    db_repo = ServerDatabase()
    robots = load_fleet(db_repo, get_process_manager())

    ids = [r.robot_id for r in robots]
    a1, a2, a3, _ = st.columns([1, 1, 1, 1])
    if a1.button('Почати обхід усіма', type='primary', use_container_width=True, disabled=not ids):
        fleet_ops.start_inspection(graph, ids, _selected_plants(graph), get_process_manager())
        st.rerun(scope='fragment')
    if a2.button('Усіх на стоянку', use_container_width=True, disabled=not ids):
        fleet_ops.send_home(ids, get_process_manager())
        st.rerun(scope='fragment')
    if a3.button('Зупинити всіх', use_container_width=True, disabled=not ids):
        fleet_ops.stop(ids)
        st.rerun(scope='fragment')

    render_robot_cards(robots, graph, controls=True)

    st.markdown('**Журнал подій**')
    logs = db_repo.logs.list_logs(limit=30)
    if not logs:
        st.caption("Подій ще немає. Вони з'являться, щойно 'робоплатформи почнуть працювати.")
        return
    df = pd.DataFrame(logs)
    table = pd.DataFrame(
        {
            'Час': df['timestamp_ms'].map(local_time),
            'Робоплатформа': df['robot_id'].replace({'system': 'Система'}),
            'Тип': df['level'].map(log_level_label),
            'Подія': df['message'].astype(str).map(humanize),
        }
    )
    st.dataframe(table, use_container_width=True, hide_index=True)


def render_robots_tab(graph: GreenhouseGraph) -> None:
    st.subheader('Робоплатформи')

    plant_ids = graph.plant_ids
    with st.container(border=True):
        st.markdown('**Що оглянути**')
        st.checkbox('Усі рослини', value=True, key=ALL_PLANTS_KEY)
        if not st.session_state.get(ALL_PLANTS_KEY, True):
            st.multiselect(
                'Оберіть рослини',
                options=plant_ids,
                default=plant_ids[:1],
                format_func=node_label,
                key=PLANTS_KEY,
            )
        st.caption(
            'Кнопка «Почати обхід» на картці робоплатформи відправляє його оглянути ці рослини. '
            '«Почати обхід усіма» ділить рослини між робоплатформами. Стан оновлюється кожні '
            f'{REFRESH_SEC} с.'
        )

    _live_robots(graph)

    st.divider()
    _render_robot_settings(graph)


def _render_robot_settings(graph: GreenhouseGraph) -> None:
    st.markdown('**Список робоплатформ**')
    db_repo = ServerDatabase()
    proc_mgr = get_process_manager()
    configs = db_repo.robots.list_robot_configs()
    robots = load_fleet(db_repo, proc_mgr)

    duplicated = [d for d, cnt in Counter(r.base_node for r in robots).items() if cnt > 1]
    if duplicated:
        st.warning(
            f'Кілька робоплатформ мають спільну стоянку: {', '.join(node_label(d) for d in duplicated)}. '
            'Додайте окрему стоянку для кожної робоплатформи у вкладці «Налаштування» і закріпіть її нижче.'
        )
    missing = [r for r in robots if r.base_node not in graph.nodes]
    for r in missing:
        st.warning(f'Стоянка робоплатформи {r.robot_id} ({node_label(r.base_node)}) відсутня на карті.')

    base_nodes = [nid for nid, n in graph.nodes.items() if n.node_type == 'base']
    dock_options = base_nodes or [nid for nid, n in graph.nodes.items() if n.node_type != 'plant'] or ['Base']

    col_add, col_del = st.columns(2)
    with col_add:
        with st.expander('Додати робоплатформу або змінити її стоянку', expanded=False):
            with st.form('upsert_robot_config_form'):
                robot_id_input = st.text_input('Назва робоплатформи', placeholder='Robot3')
                selected_dock = st.selectbox('Стоянка робоплатформи', options=dock_options, format_func=node_label)
                submitted = st.form_submit_button('Зберегти', type='primary')
            if submitted:
                cleaned = robot_id_input.strip()
                if not is_valid_id(cleaned):
                    st.error(f'Некоректна назва робоплатформи: {ID_RULE}.')
                else:
                    db_repo.robots.upsert_robot_config(cleaned, selected_dock, int(time.time() * 1000))
                    st.success(f'Робоплатформа «{cleaned}» закріплена за стоянкою «{node_label(selected_dock)}».')
                    st.rerun()

    with col_del:
        with st.expander('Видалити робоплатформу', expanded=False):
            removable = sorted({r.robot_id for r in robots} | set(configs))
            if not removable:
                st.caption('Ще немає збережених робоплатформ.')
            else:
                del_rid = st.selectbox('Оберіть робоплатформу', options=removable)
                confirm = st.checkbox(f'Так, видалити «{del_rid}»', key='confirm_delete_robot')
                if st.button('Видалити', disabled=not confirm):
                    proc_mgr.stop_daemon(del_rid)
                    db_repo.robots.delete_robot(del_rid)
                    custom = st.session_state.get('custom_robots', [])
                    if del_rid in custom:
                        custom.remove(del_rid)
                    st.session_state.pop('confirm_delete_robot', None)
                    st.success(f'Робоплатформу «{del_rid}» видалено.')
                    st.rerun()
 