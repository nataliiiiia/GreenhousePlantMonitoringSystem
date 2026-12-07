from __future__ import annotations

import streamlit as st

from greenhouse.dashboard.auth import require_login
from greenhouse.dashboard.data import load_diagnoses_df
from greenhouse.dashboard.overview import render_overview
from greenhouse.dashboard.plants_view import render_plants_tab
from greenhouse.dashboard.robots_view import render_robots_tab
from greenhouse.dashboard.setup_view import render_setup_tab
from greenhouse.storage import GraphRepository

st.set_page_config(page_title='Система моніторингу рослин в теплиці', layout='wide')


def main() -> None:
    if not require_login():
        return
    st.title('Система моніторингу рослин в теплиці')

    graph_repo = GraphRepository()
    graph = graph_repo.load()
    df_diag, db_warnings = load_diagnoses_df()
    for warn in db_warnings:
        st.warning(warn)

    tab_overview, tab_robots, tab_plants, tab_setup = st.tabs(
        ['Огляд', 'Робоплатформи', 'Рослини', 'Налаштування']
    )
    with tab_overview:
        render_overview(graph)
    with tab_robots:
        render_robots_tab(graph)
    with tab_plants:
        render_plants_tab(graph, df_diag)
    with tab_setup:
        render_setup_tab(graph, graph_repo, df_diag)


if __name__ == '__main__':
    main()
