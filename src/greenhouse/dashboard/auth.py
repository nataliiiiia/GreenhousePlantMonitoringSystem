from __future__ import annotations

import hmac
import os
import time

import streamlit as st

PASSWORD_ENV = 'GREENHOUSE_DASHBOARD_PASSWORD'
_SESSION_KEY = 'greenhouse_auth_ok'


def _expected_password() -> str:
    return os.getenv(PASSWORD_ENV, '')


def check_password(candidate: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest(candidate.encode(), expected.encode())


def require_login() -> bool:
    expected = _expected_password()
    if not expected:
        st.sidebar.warning(
            'Вхід без пароля: будь-хто з доступом до цієї сторінки може керувати робоплатформами. '
            f'Щоб увімкнути пароль, задайте змінну середовища {PASSWORD_ENV}.'
        )
        return True

    if st.session_state.get(_SESSION_KEY):
        if st.sidebar.button('Вийти'):
            st.session_state[_SESSION_KEY] = False
            st.rerun()
        return True

    st.title('Вхід у систему моніторингу теплиці')
    with st.form('login_form'):
        password = st.text_input('Пароль', type='password')
        submitted = st.form_submit_button('Увійти', type='primary')
    if submitted:
        if check_password(password, expected):
            st.session_state[_SESSION_KEY] = True
            st.rerun()
        else:
            time.sleep(1.0) 
            st.error('Неправильний пароль.')
    return False
