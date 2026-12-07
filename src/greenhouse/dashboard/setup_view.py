from __future__ import annotations

import pandas as pd
import streamlit as st

from greenhouse.dashboard.cleanup_view import render_cleanup_section
from greenhouse.dashboard.crud_forms import render_crud_panel
from greenhouse.dashboard.labels import node_label
from greenhouse.dashboard.map_view import SELECTED_PLANT_KEY, render_map
from greenhouse.domain.graph_ops import compute_edge_distances
from greenhouse.domain.models import GreenhouseGraph
from greenhouse.storage import GraphRepository


def render_setup_tab(graph: GreenhouseGraph, graph_repo: GraphRepository, df_diag: pd.DataFrame) -> None:
    tab_plan, tab_cleanup = st.tabs(['План теплиці', 'Очищення даних'])
    with tab_plan:
        _render_plan(graph, graph_repo, df_diag)
    with tab_cleanup:
        render_cleanup_section()


def _render_plan(graph: GreenhouseGraph, graph_repo: GraphRepository, df_diag: pd.DataFrame) -> None:
    st.caption(
        'Тут змінюється план теплиці: де стоять рослини, якими шляхами їздять роботи і де їхні стоянки. '
        'Натисніть на рослину на карті, щоб одразу відкрити її для редагування.'
    )
    col_map, col_edit = st.columns([1.3, 1])
    with col_map:
        selected = render_map(graph, df_diag, key='setup_map', height=480)
        edge_rows = compute_edge_distances(graph)
        with st.expander('Відстані між точками маршруту', expanded=False):
            if edge_rows:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {'Звідки': node_label(e.from_node), 'Куди': node_label(e.to_node), 'Відстань, м': e.distance_m}
                            for e in edge_rows
                        ]
                    ),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption('Точки ще не поєднані між собою.')
    with col_edit:
        selected = st.session_state.get(SELECTED_PLANT_KEY, selected)
        render_crud_panel(graph, graph_repo, selected, selected)
