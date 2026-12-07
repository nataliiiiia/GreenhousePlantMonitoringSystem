from __future__ import annotations

import math

import streamlit as st

from greenhouse.domain.graph_ops import (
    add_edge_unique,
    add_node,
    compute_edge_distances,
    compute_point_from_polar,
    delete_node,
    remove_edge_by_index,
    reposition_node_at_distance,
)
from greenhouse.dashboard.labels import node_label, node_type_label
from greenhouse.domain.models import VALID_NODE_TYPES, GraphNode, GreenhouseGraph
from greenhouse.storage import GraphRepository


def render_crud_panel(
    graph: GreenhouseGraph,
    graph_repo: GraphRepository,
    selected_plant: str | None,
    selected_node: str | None,
) -> None:
    crud_section = st.radio(
        "Редагувати об'єкт:",
        options=['Рослини', 'Точки на карті'],
        horizontal=True,
    )

    if crud_section == 'Рослини':
        _render_plant_crud(graph, graph_repo, selected_plant)
    else:
        _render_node_and_edge_crud(graph, graph_repo, selected_node)


def _render_plant_crud(
    graph: GreenhouseGraph,
    graph_repo: GraphRepository,
    selected_plant: str | None,
) -> None:
    plant_ids = graph.plant_ids
    all_node_ids = list(graph.nodes.keys())

    with st.expander('Додати рослину', expanded=False):
        prev_options = ["(не з'єднувати)"] + all_node_ids
        prev_for_plant = st.selectbox(
            'Біля якої точки розташована',
            options=prev_options,
            format_func=node_label,
            key='create_plant_prev',
        )
        px_base = graph.nodes[prev_for_plant].x if prev_for_plant in graph.nodes else 0.0
        py_base = graph.nodes[prev_for_plant].y if prev_for_plant in graph.nodes else 0.0

        with st.form('create_plant_form'):
            new_pid = st.text_input(
                'Внутрішня назва рослини', 
                value=f'plant_{len(plant_ids) + 1}', 
                help='Формат plant_<ряд>_<номер з 0>, наприклад plant_1_0, показується як «Ряд 1, кущ 1».'
            )

            mode = st.radio(
                'Спосіб задання точки огляду робоплатформою',
                options=['Відстань і кут від попередньої точки', 'Координати на карті (X, Y)'],
            )
            c1, c2 = st.columns(2)
            with c1:
                dist_from_prev = st.number_input(
                    'Відстань від попередньої точки (м)',
                    min_value=0.05,
                    max_value=30.0,
                    value=0.80,
                    step=0.05,
                )
                direct_x = st.number_input('Зупинка робоплатформи, X (м)', value=px_base, step=0.05)

            with c2:
                angle_deg = st.number_input(
                    'Кут від попередньої точки (°)',
                    min_value=-180.0,
                    max_value=180.0,
                    value=-90.0,
                    step=5.0,
                )
                direct_y = st.number_input('Зупинка робоплатформи, Y (м)', value=py_base, step=0.05)

            c3, c4 = st.columns(2)
            with c3:
                plant_x_offset = st.number_input('Наскільки кущ правіше від зупинки, X (м)', value=0.80, step=0.05)
            with c4:
                plant_y_offset = st.number_input('Наскільки кущ вище від зупинки, Y (м)', value=0.0, step=0.05)

            submitted = st.form_submit_button('Додати рослину')

        if submitted:
            if mode == 'Відстань і кут від попередньої точки':
                stop_x, stop_y = compute_point_from_polar(px_base, py_base, dist_from_prev, angle_deg)
            else:
                stop_x, stop_y = round(float(direct_x), 3), round(float(direct_y), 3)

            new_node = GraphNode(
                node_id=new_pid.strip(),
                x=stop_x,
                y=stop_y,
                node_type='plant',
                plant_x=round(stop_x + float(plant_x_offset), 3),
                plant_y=round(stop_y + float(plant_y_offset), 3),
            )
            try:
                connect_to = prev_for_plant if prev_for_plant in graph.nodes else None
                add_node(graph, new_node, connect_to=connect_to)
                graph_repo.save(graph)
                st.success(f'Рослину «{node_label(new_node.node_id)}» додано.')
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    with st.expander('Змінити або видалити рослину', expanded=False):
        if not plant_ids:
            st.info('На карті ще нема рослин.')
            return

        edit_pid = st.selectbox(
            'Оберіть рослину',
            options=plant_ids,
            format_func=node_label,
            index=plant_ids.index(selected_plant) if selected_plant in plant_ids else 0,
            key='edit_plant_select',
        )
        node = graph.nodes[edit_pid]
        connected_prevs = [
            (u if v == edit_pid else v) for u, v in graph.edges if u == edit_pid or v == edit_pid
        ]

        with st.form('update_plant_form'):
            u1, u2 = st.columns(2)
            with u1:
                upd_x = st.number_input('Зупинка робоплатформи, X (м)', value=node.x, step=0.05)
                upd_px = st.number_input('Де стоїть кущ, X (м)', value=node.effective_plant_x, step=0.05)
            with u2:
                upd_y = st.number_input('Зупинка робоплатформи, Y (м)', value=node.y, step=0.05)
                upd_py = st.number_input('Де стоїть кущ, Y (м)', value=node.effective_plant_y, step=0.05)

            ref_choices = ['(не змінювати відстань)'] + [n for n in all_node_ids if n != edit_pid]
            default_ref_idx = (
                ref_choices.index(connected_prevs[0])
                if connected_prevs and connected_prevs[0] in ref_choices
                else 0
            )
            ref_node = st.selectbox(
                'Від якої точки міряти відстань', options=ref_choices, index=default_ref_idx, format_func=node_label
                )

            cur_ref_dist = 0.80
            if ref_node in graph.nodes:
                rn = graph.nodes[ref_node]
                cur_ref_dist = round(math.hypot(node.x - rn.x, node.y - rn.y), 3)

            target_dist = st.number_input(
                'Нова відстань до неї (м)',
                min_value=0.05,
                max_value=30.0,
                value=max(0.05, cur_ref_dist),
                step=0.05,
            )
            apply_dist = st.checkbox('Змістити рослину на цю відстань', value=False)
            upd_submitted = st.form_submit_button('Зберегти зміни')

        if upd_submitted:
            node.x = round(float(upd_x), 3)
            node.y = round(float(upd_y), 3)
            node.plant_x = round(float(upd_px), 3)
            node.plant_y = round(float(upd_py), 3)
            if apply_dist and ref_node in graph.nodes:
                reposition_node_at_distance(graph, ref_node, edit_pid, float(target_dist))

            graph_repo.save(graph)
            st.success(f'Рослину «{node_label(edit_pid)}» оновлено.')
            st.rerun()

        confirm_plant = st.checkbox(f'Так, видалити «{node_label(edit_pid)}»', key=f'confirm_del_plant_{edit_pid}')
        if st.button('Видалити рослину', type='secondary', disabled=not confirm_plant):
            try:
                delete_node(graph, edit_pid)
                graph_repo.save(graph)
                st.success(f'Рослину «{node_label(edit_pid)}» видалено.')
                st.rerun()

            except (KeyError, ValueError) as exc:
                st.error(str(exc))


def _render_node_and_edge_crud(
    graph: GreenhouseGraph,
    graph_repo: GraphRepository,
    selected_node: str | None,
) -> None:
    
    all_node_ids = list(graph.nodes.keys())
    edge_rows = compute_edge_distances(graph)

    with st.expander('Додати точку', expanded=False):
        anchor_options = ['(початок координат 0, 0)'] + all_node_ids
        anchor_node = st.selectbox(
            'Від якої точки відміряти',
            options=anchor_options,
            format_func=node_label,
            index=anchor_options.index(selected_node) if selected_node in anchor_options else 0,
            key='create_pt_anchor',
        )
        ax_val = graph.nodes[anchor_node].x if anchor_node in graph.nodes else 0.0
        ay_val = graph.nodes[anchor_node].y if anchor_node in graph.nodes else 0.0

        with st.form('create_point_form'):
            new_nid = st.text_input('Назва нової точки', value=f'wp_{len(all_node_ids) + 1}')
            new_ntype = st.selectbox('Що це за точка', options=list(VALID_NODE_TYPES), index=1, format_func=node_type_label)
            pt_mode = st.radio(
                'Як задати положення точки',
                options=['Відстань і кут від опорної точки', 'Координати на карті (X, Y)'],
            )
            p1, p2 = st.columns(2)
            with p1:
                pt_dist = st.number_input('Відстань (м)', min_value=0.05, max_value=30.0, value=0.80, step=0.05)
                pt_x = st.number_input('Координата X (м)', value=ax_val, step=0.05)
            with p2:
                pt_angle = st.number_input('Кут (°)', min_value=-180.0, max_value=180.0, value=0.0, step=5.0)
                pt_y = st.number_input('Координата Y (м)', value=ay_val, step=0.05)

            connect_to_anchor = st.checkbox('Робоплатформа може їздити напряму між цими точками', value=anchor_node in graph.nodes)
            submitted = st.form_submit_button('Додати точку')

        if submitted:
            if pt_mode == 'Відстань і кут від опорної точки':
                fx, fy = compute_point_from_polar(ax_val, ay_val, pt_dist, pt_angle)
            else:
                fx, fy = round(float(pt_x), 3), round(float(pt_y), 3)

            node_obj = GraphNode(
                node_id=new_nid.strip(),
                x=fx,
                y=fy,
                node_type=new_ntype,  # type: ignore[arg-type]
                plant_x=round(fx + 0.80, 3) if new_ntype == 'plant' else None,
                plant_y=fy if new_ntype == 'plant' else None,
            )

            try:
                connect_to = anchor_node if (connect_to_anchor and anchor_node in graph.nodes) else None
                add_node(graph, node_obj, connect_to=connect_to)
                graph_repo.save(graph)
                st.success(f'Точку «{node_label(node_obj.node_id)}» додано ({fx}, {fy}).')
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    with st.expander('Змінити або видалити точку', expanded=False):
        if all_node_ids:
            edit_nid = st.selectbox(
                'Оберіть точку',
                options=all_node_ids,
                format_func=node_label,
                index=all_node_ids.index(selected_node) if selected_node in all_node_ids else 0,
                key='edit_pt_select',
            )
            node = graph.nodes[edit_nid]
            with st.form('update_point_form'):
                e1, e2 = st.columns(2)
                with e1:
                    edit_x = st.number_input('X (м)', value=node.x, step=0.05)
                with e2:
                    edit_y = st.number_input('Y (м)', value=node.y, step=0.05)
                edit_type = st.selectbox(
                    'Що це за точка',
                    options=list(VALID_NODE_TYPES),
                    format_func=node_type_label,
                    index=VALID_NODE_TYPES.index(node.node_type),
                )
                upd_pt_submit = st.form_submit_button('Зберегти зміни')

            if upd_pt_submit:
                node.x = round(float(edit_x), 3)
                node.y = round(float(edit_y), 3)
                node.node_type = edit_type  # type: ignore[assignment]
                if edit_type == 'plant' and node.plant_x is None:
                    node.plant_x = round(node.x + 0.80, 3)
                    node.plant_y = node.y
                graph_repo.save(graph)
                st.success(f'Точку «{node_label(edit_nid)}» оновлено.')
                st.rerun()

            if edit_nid != 'Base' and node.node_type != 'base':
                confirm_point = st.checkbox(
                    f'Так, видалити «{node_label(edit_nid)}»', key=f'confirm_del_point_{edit_nid}'
                )
                if st.button('Видалити точку', disabled=not confirm_point):
                    delete_node(graph, edit_nid)
                    graph_repo.save(graph)
                    st.success(f'Точку «{node_label(edit_nid)}» видалено.')
                    st.rerun()
            else:
                st.caption('Стоянку робоплатформи видалити не можна.')

    with st.expander('Проїзди між точками', expanded=False):
        if len(all_node_ids) >= 2:
            with st.form('add_edge_form'):
                c_from, c_to = st.columns(2)
                with c_from:
                    e_from = st.selectbox('Звідки', options=all_node_ids, key='edge_a', format_func=node_label)
                with c_to:
                    e_to = st.selectbox(
                        'Куди',
                        options=all_node_ids,
                        format_func=node_label,
                        index=min(1, len(all_node_ids) - 1),
                        key='edge_b',
                    )
                create_edge_submit = st.form_submit_button('Додати проїзд')

            if create_edge_submit:
                if add_edge_unique(graph, e_from, e_to):
                    graph_repo.save(graph)
                    st.success(f'Додано проїзд {node_label(e_from)} ↔ {node_label(e_to)}.')
                    st.rerun()
                else:
                    st.warning('Оберіть дві різні точки, між якими ще немає проїзду.')

        if edge_rows:
            edge_labels = [
                f'{node_label(r.from_node)} ↔ {node_label(r.to_node)} ({r.distance_m} м)' for r in edge_rows
            ]
            chosen_label = st.selectbox('Оберіть проїзд', options=edge_labels)
            chosen_row = edge_rows[edge_labels.index(chosen_label)]

            new_edge_dist = st.number_input(
                f'Нова відстань між «{node_label(chosen_row.from_node)}» та «{node_label(chosen_row.to_node)}» (м)',
                min_value=0.05,
                max_value=30.0,
                value=max(0.05, chosen_row.distance_m),
                step=0.05,
            )
            b1, b2 = st.columns(2)
            with b1:
                if st.button('Оновити відстань'):
                    reposition_node_at_distance(
                        graph,
                        chosen_row.from_node,
                        chosen_row.to_node,
                        float(new_edge_dist),
                        shift_plant_coords=False,
                    )
                    graph_repo.save(graph)
                    st.success('Відстань оновлено.')
                    st.rerun()
            with b2:
                confirm_edge = st.checkbox('Так, видалити цей проїзд', key=f'confirm_del_edge_{chosen_row.edge_idx}')
                if st.button('Видалити проїзд', disabled=not confirm_edge):
                    remove_edge_by_index(graph, chosen_row.edge_idx)
                    graph_repo.save(graph)
                    st.success('Проїзд видалено.')
                    st.rerun()
