from __future__ import annotations

import math
from collections.abc import Iterable
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from greenhouse.dashboard.labels import (
    diagnosis_kind,
    diagnosis_label,
    node_label,
    time_ago,
)
from greenhouse.domain.models import GreenhouseGraph, TelemetrySnapshot
from greenhouse.security import safe_image_path

STATUS_COLORS = {
    'disease': '#d32f2f',
    'no_disease': '#2e7d32',
    'not_scanned': '#9e9e9e',
}
STATUS_NAMES = {
    'no_disease': 'Хвороб не виявлено',
    'disease': 'Знайдено хворобу',
    'not_scanned': 'Ще не оглянуто',
}
_BASE_COLOR = '#0d47a1'
_WAYPOINT_COLOR = '#64b5f6'
_ROBOT_COLOR = '#1b5e20'
_EDGE_COLOR = '#b0bec5'
SELECTED_PLANT_KEY = 'selected_plant'


def resolve_image_path(raw_path: str) -> Path | None:
    return safe_image_path(raw_path)


def latest_by_plant(df_diag: pd.DataFrame) -> dict[str, pd.Series]:
    if df_diag.empty:
        return {}
    ordered = df_diag.sort_values('timestamp_ms', ascending=False)
    return {str(pid): grp.iloc[0] for pid, grp in ordered.groupby('plant_id', sort=False)}


def build_map_figure(
    graph: GreenhouseGraph,
    df_diag: pd.DataFrame,
    robots: Iterable[TelemetrySnapshot] = (),
    selected_plant: str | None = None,
    height: int = 520,
) -> go.Figure:
    latest = latest_by_plant(df_diag)
    fig = go.Figure()

    xs: list[float | None] = []
    ys: list[float | None] = []
    mid_x, mid_y, mid_text = [], [], []
    for u, v in graph.edges:
        if u in graph.nodes and v in graph.nodes:
            nu, nv = graph.nodes[u], graph.nodes[v]
            xs += [nu.x, nv.x, None]
            ys += [nu.y, nv.y, None]
            mid_x.append((nu.x + nv.x) / 2)
            mid_y.append((nu.y + nv.y) / 2)
            dist = math.hypot(nv.x - nu.x, nv.y - nu.y)
            mid_text.append(f'{node_label(u)} — {node_label(v)}: {dist:.2f} м')
    fig.add_trace(
        go.Scatter(
            x=xs, y=ys, mode='lines', line=dict(color=_EDGE_COLOR, width=2),
            hoverinfo='skip', showlegend=False,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=mid_x, y=mid_y, mode='markers', marker=dict(size=10, opacity=0),
            hovertext=mid_text, hoverinfo='text', showlegend=False,
        )
    )

    plants_by_kind: dict[str, list] = {k: [] for k in STATUS_COLORS}
    for node_id in graph.plant_ids:
        node = graph.nodes[node_id]
        row = latest.get(node_id)
        raw = str(row['disease_class']) if row is not None else None
        kind = diagnosis_kind(raw)
        hover = f'<b>{node_label(node_id)}</b><br>{diagnosis_label(raw)}'
        if row is not None:
            if kind == 'disease':
                hover += f'<br>Точність розпізнавання: {row['confidence'] * 100:.0f}%'
            hover += f'<br>Оглянуто {time_ago(int(row['timestamp_ms']))}'
        hover += '<br><i>Натисніть, щоб відкрити</i>'
        plants_by_kind[kind].append((node_id, node, hover))
        fig.add_trace(
            go.Scatter(
                x=[node.x, node.effective_plant_x], y=[node.y, node.effective_plant_y],
                mode='lines', line=dict(color=STATUS_COLORS[kind], width=1, dash='dot'),
                hoverinfo='skip', showlegend=False,
            )
        )

    for kind, items in plants_by_kind.items():
        fig.add_trace(
            go.Scatter(
                x=[n.effective_plant_x for _, n, _ in items],
                y=[n.effective_plant_y for _, n, _ in items],
                mode='markers+text',
                marker=dict(
                    size=[24 if nid == selected_plant else 18 for nid, _, _ in items],
                    color=STATUS_COLORS[kind],
                    line=dict(
                        color=['#000000' if nid == selected_plant else '#ffffff' for nid, _, _ in items],
                        width=[3 if nid == selected_plant else 1.5 for nid, _, _ in items],
                    ),
                ),
                text=[node_label(nid) for nid, _, _ in items],
                textposition='top center',
                textfont=dict(size=10),
                hovertext=[h for _, _, h in items],
                hoverinfo='text',
                customdata=[nid for nid, _, _ in items],
                selected=dict(marker=dict(opacity=1)),
                unselected=dict(marker=dict(opacity=1)),
                name=STATUS_NAMES[kind],
                showlegend=True,
            )
        )

    for node_type, color, symbol, name in (
        ('base', _BASE_COLOR, 'diamond', 'Стоянка робоплатформи'),
        ('waypoint', _WAYPOINT_COLOR, 'triangle-up', 'Точка маршруту'),
    ):
        items = [(nid, n) for nid, n in graph.nodes.items() if n.node_type == node_type]
        fig.add_trace(
            go.Scatter(
                x=[n.x for _, n in items], y=[n.y for _, n in items],
                mode='markers', marker=dict(size=13, color=color, symbol=symbol),
                hovertext=[node_label(nid) for nid, _ in items], hoverinfo='text',
                name=name, showlegend=bool(items),
            )
        )

    robots = list(robots)
    if robots:
        fig.add_trace(
            go.Scatter(
                x=[r.x for r in robots], y=[r.y for r in robots],
                mode='markers+text',
                marker=dict(size=20, color=_ROBOT_COLOR, symbol='square', line=dict(color='white', width=2)),
                text=[r.robot_id for r in robots], textposition='bottom center',
                hovertext=[
                    f'<b>{r.robot_id}</b><br>Заряд {r.battery_level:.0f}%<br>Дані {time_ago(r.timestamp_ms)}'
                    for r in robots
                ],
                hoverinfo='text', name='Робоплатформа',
            )
        )

    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=10, b=60),
        plot_bgcolor='#f7f9f7',
        clickmode='event+select',
        dragmode='pan',
        legend=dict(orientation='h', yanchor='top', y=-0.08, x=0),
        hoverlabel=dict(bgcolor='white'),
    )
    fig.update_xaxes(showgrid=True, gridcolor='#e0e0e0', zeroline=False, title=None, ticksuffix=' м')
    fig.update_yaxes(
        showgrid=True, gridcolor='#e0e0e0', zeroline=False, title=None, ticksuffix=' м',
        scaleanchor='x', scaleratio=1,
    )
    return fig


def render_map(
    graph: GreenhouseGraph,
    df_diag: pd.DataFrame,
    robots: Iterable[TelemetrySnapshot] = (),
    key: str = 'map',
    height: int = 520,
) -> str | None:
    selected = st.session_state.get(SELECTED_PLANT_KEY)
    fig = build_map_figure(graph, df_diag, robots, selected, height)
    event = st.plotly_chart(
        fig,
        use_container_width=True,
        key=key,
        on_select='rerun',
        selection_mode='points',
        config={'displayModeBar': False, 'scrollZoom': True},
    )
    points = (getattr(event, 'selection', None) or {}).get('points', []) if event else []
    for point in points:
        plant_id = point.get('customdata')
        if isinstance(plant_id, list):
            plant_id = plant_id[0] if plant_id else None
        if plant_id in graph.nodes and plant_id != selected:
            st.session_state[SELECTED_PLANT_KEY] = plant_id
            st.rerun()
    return st.session_state.get(SELECTED_PLANT_KEY)
