from __future__ import annotations

import os
import subprocess
import sys

from greenhouse.config import CONFIG, PROJECT_ROOT
from greenhouse.security import require_valid_id


class AgentProcessManager:

    def __init__(self, enabled: bool | None = None) -> None:
        self._processes: dict[str, subprocess.Popen] = {}
        self.enabled = CONFIG.fleet.manage_local_agents if enabled is None else enabled

    def is_running(self, robot_id: str) -> bool:
        proc = self._processes.get(robot_id)
        return proc is not None and proc.poll() is None

    def start_daemon(self, robot_id: str) -> bool:
        require_valid_id(robot_id, 'ID робоплатформи')
        if not self.enabled or self.is_running(robot_id):
            return False

        env = os.environ.copy()
        src_path = str(PROJECT_ROOT / 'src')
        root_path = str(PROJECT_ROOT)
        existing_pp = env.get('PYTHONPATH', '')
        env['PYTHONPATH'] = os.pathsep.join(
            p for p in [src_path, root_path, existing_pp] if p
        )
        env.pop('GREENHOUSE_OPERATOR_TOKEN', None)
        robot_token = env.get(f'GREENHOUSE_ROBOT_TOKEN_{robot_id}', '')
        if robot_token:
            env['GREENHOUSE_ROBOT_TOKEN'] = robot_token
        else:
            env.pop('GREENHOUSE_ROBOT_TOKEN', None)

        cmd = [
            sys.executable,
            '-m',
            'greenhouse.agent.main',
            '--robot',
            robot_id,
        ]
        self._processes[robot_id] = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            env=env,
        )
        return True

    def stop_daemon(self, robot_id: str) -> None:
        proc = self._processes.get(robot_id)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._processes.pop(robot_id, None)

    def running_robots(self) -> list[str]:
        return [rid for rid, proc in self._processes.items() if proc.poll() is None]
    