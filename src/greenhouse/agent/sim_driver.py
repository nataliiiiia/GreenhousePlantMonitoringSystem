from __future__ import annotations

import logging
import threading

import cv2
import numpy as np
from coppeliasim_zmqremoteapi_client import RemoteAPIClient

logger = logging.getLogger(__name__)


class CoppeliaSimDriver:

    def __init__(self, robot_id: str) -> None:
        self.robot_id = robot_id
        self.robot_path = f'/{robot_id}'
        self._lock = threading.Lock()
        self._halted = False

        self._client = RemoteAPIClient()
        self._sim = self._client.require('sim')

        with self._lock:
            self._robot = self._sim.getObject(self.robot_path)
            self._camera = self._find_child_object(
                ['Camera1', 'Camera2', 'Camera', 'Vision_sensor']
            )
            self._proximity = self._find_child_object(
                ['Ultrasonic1', 'Ultrasonic2', 'Ultrasonic', 'Proximity_sensor']
            )
            self._fl = self._find_wheel_joint('fl_joint', 'fl_respondable', 'front_left_wheel')
            self._bl = self._find_wheel_joint('bl_joint', 'bl_respondable', 'back_left_wheel')
            self._fr = self._find_wheel_joint('fr_joint', 'fr_respondable', 'front_right_wheel')
            self._br = self._find_wheel_joint('br_joint', 'br_respondable', 'back_right_wheel')

        self.stop_wheels()

    def get_pose(self) -> tuple[float, float, float]:
        with self._lock:
            pos = self._sim.getObjectPosition(self._robot, -1)
            ori = self._sim.getObjectOrientation(self._robot, -1)
        return float(pos[0]), float(pos[1]), float(ori[2])

    def read_proximity(self) -> tuple[bool, float]:
        with self._lock:
            detected, dist, *_ = self._sim.readProximitySensor(self._proximity)
        return bool(detected), float(dist)

    def capture_rgb_frame(self) -> np.ndarray:
        with self._lock:
            img_bytes, res = self._sim.getVisionSensorImg(self._camera)
        img_rgb = np.frombuffer(img_bytes, dtype=np.uint8).reshape(res[1], res[0], 3)
        return cv2.flip(img_rgb, 0)

    def set_velocity(self, left: float, right: float) -> None:
        with self._lock:
            if self._halted:
                return
            self._sim.setJointTargetVelocity(self._fl, left)
            self._sim.setJointTargetVelocity(self._bl, left)
            self._sim.setJointTargetVelocity(self._fr, -right)
            self._sim.setJointTargetVelocity(self._br, -right)

    def stop_wheels(self) -> None:
        with self._lock:
            self._zero_wheels_locked()

    def reset_pose(self, x: float, y: float, theta: float) -> None:
        ...

    def battery_level(self) -> float:
        return 100.0

    def halt(self) -> None:
        with self._lock:
            self._halted = True
            self._zero_wheels_locked()

    def resume(self) -> None:
        with self._lock:
            self._halted = False

    def _zero_wheels_locked(self) -> None:
        for joint in (self._fl, self._bl, self._fr, self._br):
            self._sim.setJointTargetVelocity(joint, 0.0)

    def _find_child_object(self, candidates: list[str]) -> int:
            for name in candidates:
                try:
                    return int(self._sim.getObject(f'{self.robot_path}/{name}'))
                except Exception:
                    continue
            raise RuntimeError(
                f'[{self.robot_id}] Objects {candidates} not found in {self.robot_path}'
            )
    

    def _find_wheel_joint(self, joint_name: str, resp_name: str, wheel_name: str) -> int:
            paths = [
                f'{self.robot_path}/{joint_name}/{resp_name}/{wheel_name}',
                f'{self.robot_path}/{joint_name}/{wheel_name}',
                f'{self.robot_path}/{wheel_name}',
            ]
            for path in paths:
                try:
                    return int(self._sim.getObject(path))
                except Exception:
                    continue
            raise RuntimeError(f'[{self.robot_id}] Wheel not found {wheel_name}')
    