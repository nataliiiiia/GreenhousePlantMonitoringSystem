from __future__ import annotations

import time
from datetime import date, datetime, timedelta

import streamlit as st

from greenhouse.dashboard.labels import local_time
from greenhouse.storage.cleanup import (
    DAY_MS,
    KIND_DIAGNOSES,
    KIND_LOGS,
    KIND_MISSIONS,
    CleanupResult,
    DataCleaner,
)

RETENTION_OPTIONS = [0, 7, 30, 90, 180, 365]
AGE_OPTIONS = [7, 30, 90, 180, 365]

MODE_ALL = 'Усі дані'
MODE_OLDER = 'Старіше ніж:'
MODE_RANGE = 'За датою'


def _mb(num_bytes: int) -> str:
    return f'{num_bytes / (1024 * 1024):.1f} МБ'


def _days_label(days: int) -> str:
    if days == 0:
        return 'Не видаляти автоматично'
    return {7: '7 днів', 30: '30 днів', 90: '3 місяці', 180: '6 місяців', 365: '1 рік'}.get(days, f'{days} дн.')


def _local_midnight_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day).timestamp() * 1000)


def _describe(result: CleanupResult) -> str:
    parts = []
    if result.diagnoses:
        parts.append(f'оглядів: {result.diagnoses}')
    if result.images:
        parts.append(f'фото: {result.images} ({_mb(result.image_bytes)})')
    if result.logs:
        parts.append(f'подій журналу: {result.logs}')
    if result.missions:
        parts.append(f'завершених завдань: {result.missions}')
    return ', '.join(parts)


def render_cleanup_section(cleaner: DataCleaner | None = None) -> None:
    cleaner = cleaner or DataCleaner()

    flash = st.session_state.pop('cleanup_flash', None)
    if flash:
        getattr(st, flash[0])(flash[1])

    usage = cleaner.usage()
    st.markdown('**Що зараз зберігається**')
    m1, m2, m3, m4 = st.columns(4)
    m1.metric('Оглядів', usage.diagnoses)
    m2.metric('Фото', usage.images, help=_mb(usage.image_bytes))
    m3.metric('Подій у журналі', usage.logs)
    m4.metric('Завдань робоплатформ', usage.missions)
    if usage.oldest_ms is not None:
        st.caption(f'Найстаріший запис: {local_time(usage.oldest_ms, '%d.%m.%Y')}. Фото займають {_mb(usage.image_bytes)}.')

    col_manual, col_auto = st.columns([1.4, 1])
    with col_manual, st.container(border=True):
        _render_manual(cleaner)
    with col_auto, st.container(border=True):
        _render_auto(cleaner)


def _render_manual(cleaner: DataCleaner) -> None:
    st.markdown('**Видалити зараз**')
    mode = st.radio('Що видалити', [MODE_OLDER, MODE_RANGE, MODE_ALL], horizontal=True, key='cleanup_mode')

    from_ms: int | None = None
    to_ms: int | None = None
    if mode == MODE_OLDER:
        days = st.selectbox('Видалити дані, старші за', AGE_OPTIONS, index=1, format_func=_days_label)
        to_ms = int(time.time() * 1000) - days * DAY_MS
    elif mode == MODE_RANGE:
        today = date.today()
        picked = st.date_input(
            'Період',
            value=(today - timedelta(days=30), today - timedelta(days=1)),
            max_value=today,
            format='DD.MM.YYYY',
        )
        if not isinstance(picked, (tuple, list)) or len(picked) != 2:
            st.caption('Оберіть дату початку й дату кінця періоду.')
            return
        start, end = picked
        from_ms = _local_midnight_ms(start)
        to_ms = _local_midnight_ms(end + timedelta(days=1))

    st.markdown('Які дані')
    kinds: set[str] = set()
    if st.checkbox('Результати оглядів і фото', value=True, key='cleanup_diag'):
        kinds.add(KIND_DIAGNOSES)
    if st.checkbox('Журнал подій', value=True, key='cleanup_logs'):
        kinds.add(KIND_LOGS)
    if st.checkbox(
        'Історія завдань робоплатформ',
        value=True,
        key='cleanup_missions',
        help='Завдання, які робоплатформа ще виконує або чекає, не видаляються.',
    ):
        kinds.add(KIND_MISSIONS)
    if not kinds:
        st.caption('Позначте хоча б один вид даних.')
        return

    preview = cleaner.cleanup(from_ms, to_ms, kinds, dry_run=True)
    if preview.total == 0:
        st.info('За цей період немає даних для видалення.')
        return
    st.warning(f'Буде видалено назавжди: {_describe(preview)}. Відновити їх не можна.')
    confirm = st.checkbox('Так, видалити ці дані', key='cleanup_confirm')
    if st.button('Видалити', type='primary', disabled=not confirm):
        result = cleaner.cleanup(from_ms, to_ms, kinds)
        st.cache_data.clear()
        st.session_state.pop('cleanup_confirm', None)
        text = f'Видалено: {_describe(result) or 'нічого'}.'
        if result.errors:
            st.session_state['cleanup_flash'] = ('warning', text + ' Не все вдалося: ' + '; '.join(result.errors))
        else:
            st.session_state['cleanup_flash'] = ('success', text)
        st.rerun()


def _render_auto(cleaner: DataCleaner) -> None:
    st.markdown('**Автоматичне видалення**')
    current = cleaner.get_retention_days()
    options = RETENTION_OPTIONS if current in RETENTION_OPTIONS else sorted({*RETENTION_OPTIONS, current})
    days = st.selectbox(
        'Видаляти огляди, фото, журнал і завершені завдання, старші за',
        options,
        index=options.index(current),
        format_func=_days_label,
        key='retention_days',
    )
    st.caption(
        'Перевірка відбувається раз на годину, поки запущено сервер керування робоплатформами, '
        'і одразу після його запуску.'
    )
    if days != current:
        if st.button('Зберегти', type='primary', key='retention_save'):
            cleaner.set_retention_days(days)
            st.session_state['cleanup_flash'] = (
                'success',
                'Автоматичне видалення вимкнено.' if days == 0
                else f'Дані, старші за {_days_label(days)}, видалятимуться автоматично.',
            )
            st.rerun()
