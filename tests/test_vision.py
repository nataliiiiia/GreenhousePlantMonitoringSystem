
import types

import numpy as np
import pytest

cv2 = pytest.importorskip('cv2')
if not hasattr(cv2, 'cvtColor'):
    pytest.skip('потрібен справжній OpenCV', allow_module_level=True)

from greenhouse.agent import vision as vision_mod  # noqa: E402
from greenhouse.config import CONFIG  # noqa: E402


class _FakeYOLO:
    names = {0: 'Late Blight'}

    def __init__(self, *_args, **_kwargs):
        self.frames = []

    def __call__(self, frame):
        self.frames.append(frame.copy())
        boxes = types.SimpleNamespace(data=types.SimpleNamespace(tolist=lambda: [[1, 1, 5, 5, 0.9, 0]]))
        return [types.SimpleNamespace(boxes=boxes)]


@pytest.fixture
def analyzer(tmp_path, monkeypatch):
    monkeypatch.setattr(vision_mod, 'YOLO', _FakeYOLO)
    return vision_mod.PlantVisionAnalyzer(model_path=tmp_path / 'fake.pt', captures_dir=tmp_path)


def _red_rgb_frame() -> np.ndarray:
    frame = np.zeros((40, 40, 3), dtype=np.uint8)
    frame[..., 0] = 200
    return frame


def test_model_gets_bgr_frame(analyzer):
    analyzer.analyze('Robot1', 'plant_1_0', _red_rgb_frame())
    seen = analyzer._model.frames[0]
    assert seen[20, 20].tolist() == [0, 0, 200]


def test_no_detections_means_no_disease(analyzer, monkeypatch):
    monkeypatch.setattr(
        analyzer._model, '__class__',
        type('Empty', (_FakeYOLO,), {'__call__': lambda self, f: [types.SimpleNamespace(
            boxes=types.SimpleNamespace(data=types.SimpleNamespace(tolist=lambda: [])))]}),
    )
    record = analyzer.analyze('Robot1', 'plant_1_0', _red_rgb_frame())
    assert record.disease_class == CONFIG.vision.no_detection_label and record.confidence == 0.0
