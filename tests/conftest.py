import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

for _name, _attr in (
    ('cv2', None),
    ('ultralytics', 'YOLO'),
    ('coppeliasim_zmqremoteapi_client', 'RemoteAPIClient'),
):
    try:
        __import__(_name)
    except ImportError:
        _mod = types.ModuleType(_name)
        if _attr:
            setattr(_mod, _attr, object)
        sys.modules[_name] = _mod
