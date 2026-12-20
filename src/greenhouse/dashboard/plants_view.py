from __future__ import annotations

import pandas as pd
import streamlit as st

from greenhouse.dashboard.labels import diagnosis_kind, diagnosis_label, local_time, node_label
from greenhouse.dashboard.map_view import SELECTED_PLANT_KEY, latest_by_plant, resolve_image_path
from greenhouse.domain.models import GreenhouseGraph


def _with_kind(df_diag: pd.DataFrame) -> pd.DataFrame:
    df = df_diag.copy()
    df['kind'] = df['disease_class'].astype(str).map(diagnosis_kind)
    return df


def render_plants_tab(graph: GreenhouseGraph, df_diag: pd.DataFrame) -> None:
    st.subheader('Рослини')
    plant_ids = graph.plant_ids
    if not plant_ids:
        st.info('На карті відсутні рослини. Додайте їх у вкладці «Налаштування».')
        return

    df = _with_kind(df_diag)
    latest = latest_by_plant(df_diag)
    kinds = [diagnosis_kind(str(latest[p]['disease_class'])) if p in latest else 'not_scanned' for p in plant_ids]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric('Рослин у теплиці', len(plant_ids))
    m2.metric('Зараз із хворобою', kinds.count('disease'))
    m3.metric('Хвороб не виявлено', kinds.count('no_disease'))
    m4.metric('Ще не оглянуто', kinds.count('not_scanned'))

    _render_plant_history(graph, df, plant_ids)
    st.divider()
    _render_gallery(df)
    st.divider()
    _render_statistics(df)


def _render_plant_history(graph: GreenhouseGraph, df: pd.DataFrame, plant_ids: list[str]) -> None:
    st.markdown('**Історія рослини**')
    current = st.session_state.get(SELECTED_PLANT_KEY)
    index = plant_ids.index(current) if current in plant_ids else 0
    picker, _ = st.columns([1, 2])
    chosen = picker.selectbox(
        'Рослина',
        options=plant_ids,
        index=index,
        format_func=node_label,
        help='Рослину можна обрати й кліком на карті у вкладці «Огляд».',
    )
    if chosen != current and not (current not in plant_ids and chosen == plant_ids[0]):
        st.session_state[SELECTED_PLANT_KEY] = chosen

    history = df[df['plant_id'] == chosen] if not df.empty else df
    if history.empty:
        st.info('Цю рослину ще не оглядали. Запустіть обхід у вкладці «Робоплатформи».')
        return

    photos, table_col = st.columns([1.2, 1])
    with photos:
        shown = 0
        cols = st.columns(2)
        for _, row in history.iterrows():
            img = resolve_image_path(str(row['image_path']))
            if img is None or not img.exists():
                continue
            with cols[shown % 2]:
                st.image(
                    str(img),
                    caption=f'{local_time(row['timestamp_ms'], '%d.%m %H:%M')}: '
                    f'{diagnosis_label(str(row['disease_class']))}',
                    use_container_width=True,
                )
            shown += 1
            if shown >= 6:
                break
        if shown == 0:
            st.caption('Фото цієї рослини недоступні.')
    with table_col:
        st.dataframe(
            pd.DataFrame(
                {
                    'Коли': history['timestamp_ms'].map(lambda ts: local_time(ts, '%d.%m.%Y %H:%M')),
                    'Результат': history['disease_class'].astype(str).map(diagnosis_label),
                    'Точність, %': (history['confidence'] * 100).round(0).where(history['kind'] == 'disease'),
                    'Робоплатформа': history['robot_id'],
                }
            ),
            use_container_width=True,
            hide_index=True,
        )


def _render_gallery(df: pd.DataFrame) -> None:
    st.markdown('**Фото з виявленими хворобами**')
    diseased = df[df['kind'] == 'disease'] if not df.empty else df
    if diseased.empty:
        st.caption('Хвороб поки не знайдено.')
        return

    names = sorted(diseased['disease_class'].astype(str).unique())
    chosen = st.multiselect('Які хвороби показати', options=names, default=names)
    shown = diseased[diseased['disease_class'].isin(chosen)]
    if shown.empty:
        st.caption('Оберіть хоча б одну хворобу.')
        return

    cols = st.columns(4)
    for idx, (_, row) in enumerate(shown.head(24).iterrows()):
        with cols[idx % 4]:
            img = resolve_image_path(str(row['image_path']))
            if img is not None and img.exists():
                st.image(str(img), use_container_width=True)
            else:
                st.caption('Фото недоступне')
            st.markdown(
                f'**{node_label(str(row['plant_id']))}**: {row['disease_class']}  \n'
                f'Точність {row['confidence'] * 100:.0f}%, {local_time(row['timestamp_ms'], '%d.%m %H:%M')}'
            )
    if len(shown) > 24:
        st.caption(f'Показано 24 останні фото з {len(shown)}.')


def _render_statistics(df: pd.DataFrame) -> None:
    with st.expander('Статистика оглядів', expanded=False):
        if df.empty:
            st.caption("Статистика з'явиться після першого огляду рослин.")
            return
        counts = df['kind'].value_counts()
        m1, m2, m3 = st.columns(3)
        m1.metric('Усього оглядів', len(df))
        m2.metric('Знайдено хворобу', int(counts.get('disease', 0)))
        m3.metric('Хвороб не виявлено', int(counts.get('no_disease', 0)))

        c1, c2 = st.columns(2)
        with c1:
            st.markdown('Що знаходили робоплатформи')
            st.bar_chart(df['disease_class'].astype(str).map(diagnosis_label).value_counts(), color='#1b5e20')
        with c2:
            st.markdown('Скільки разів оглянуто кожну рослину')
            st.bar_chart(df['plant_id'].astype(str).map(node_label).value_counts(), color='#1b5e20')
 