from __future__ import annotations

import streamlit as st

from greenhouse.dashboard.data import load_diagnoses_df
from greenhouse.dashboard.fleet import attention_items, get_process_manager, load_fleet
from greenhouse.dashboard.map_view import SELECTED_PLANT_KEY, render_map
from greenhouse.dashboard.robots_view import render_robot_cards
from greenhouse.domain.models import GreenhouseGraph
from greenhouse.storage import ServerDatabase

ROBOTS_REFRESH_SEC = 3
MAP_REFRESH_SEC = 10


def render_overview(graph: GreenhouseGraph) -> None:
    _live_robots()
    col_map, col_side = st.columns([1.6, 1])
    with col_map:
        _live_map(graph)
    with col_side:
        _live_attention(graph)


@st.fragment(run_every=ROBOTS_REFRESH_SEC)
def _live_robots() -> None:
    render_robot_cards(load_fleet(ServerDatabase(), get_process_manager()))


@st.fragment(run_every=MAP_REFRESH_SEC)
def _live_map(graph: GreenhouseGraph) -> None:
    st.markdown('**Карта теплиці**')
    if not graph.nodes:
        st.info('Карта ще порожня. Додайте точки у вкладці «Налаштування».')
        return
    df_diag, _ = load_diagnoses_df()
    robots = load_fleet(ServerDatabase(), get_process_manager())
    render_map(graph, df_diag, [r.telemetry for r in robots if r.telemetry], key='overview_map')
    st.caption('Наведіть на рослину, щоб побачити результат огляду.')


@st.fragment(run_every=ROBOTS_REFRESH_SEC)
def _live_attention(graph: GreenhouseGraph) -> None:
    df_diag, _ = load_diagnoses_df()
    robots = load_fleet(ServerDatabase(), get_process_manager())

    st.markdown('**Потребує уваги**')
    items = attention_items(graph, df_diag, robots)
    if not items:
        st.success('Система працює стабільно')
    for idx, item in enumerate(items):
        box = st.container(border=True)
        box.markdown(f':orange[{item.text}]' if item.level == 'error' else item.text)
        if item.plant_id and box.button('Показати на карті', key=f'attn_{idx}_{item.plant_id}'):
            st.session_state[SELECTED_PLANT_KEY] = item.plant_id
            st.rerun()
