import pytest

pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest  # noqa: E402

from greenhouse.config import PROJECT_ROOT  # noqa: E402

APP = str(PROJECT_ROOT / 'src' / 'greenhouse' / 'dashboard' / 'app.py')


def _texts(at):
    return [t.value for t in at.title] + [e.value for e in at.error] + [w.value for w in at.sidebar.warning]


def test_dashboard_requires_password(monkeypatch):
    monkeypatch.setenv('GREENHOUSE_DASHBOARD_PASSWORD', 's3cret')
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert 'Вхід у систему моніторингу теплиці' in _texts(at)
    assert not at.tabs

    at.text_input[0].input('wrong')
    at.button[0].click().run()
    assert 'Неправильний пароль.' in _texts(at)
    assert not at.tabs

    at.text_input[0].input('s3cret')
    at.button[0].click().run()
    assert 'Система моніторингу рослин в теплиці' in _texts(at)
    labels = [t.label for t in at.tabs]
    assert labels[:4] == ['Огляд', 'Робоплатформи', 'Рослини', 'Налаштування']    
    assert {'План теплиці', 'Очищення даних'} <= set(labels)
    assert not at.exception
