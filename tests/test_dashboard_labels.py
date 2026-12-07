import pytest

pytest.importorskip('streamlit')

from greenhouse.config import CONFIG  # noqa: E402
from greenhouse.dashboard.labels import diagnosis_label  # noqa: E402


def test_disease_names_are_not_translated():
    assert diagnosis_label('Late Blight') == 'Late Blight'
    assert diagnosis_label('Spider Mites') == 'Spider Mites'
    assert diagnosis_label(CONFIG.vision.no_detection_label) == 'Хвороб не виявлено'
    assert diagnosis_label('Healthy') == 'Хвороб не виявлено'
    assert diagnosis_label(None) == 'Ще не оглянуто'
