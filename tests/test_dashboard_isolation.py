import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import importlib, pkgutil, sys

BLOCKED = ('cv2', 'ultralytics', 'torch', 'coppeliasim_zmqremoteapi_client')

class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in BLOCKED:
            raise ImportError(f'dashboard імпортує {name}')
        return None

sys.meta_path.insert(0, Block())

import greenhouse.dashboard as pkg
for mod in pkgutil.iter_modules(pkg.__path__):
    importlib.import_module(f'greenhouse.dashboard.{mod.name}')
import greenhouse.dispatcher
import greenhouse.dispatcher_client
print('ok')
"""


def test_dashboard_imports_without_cv_and_simulator_libraries():
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / 'src'), str(ROOT)]))
    proc = subprocess.run(
        [sys.executable, '-c', SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.strip().endswith('ok')
