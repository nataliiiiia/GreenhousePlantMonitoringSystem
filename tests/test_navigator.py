import math
import threading
import time
from dataclasses import replace

from greenhouse.agent.navigator import RobotNavigator
from greenhouse.config import CONFIG


class _DiffDriveModel:

    def __init__(self, x, y, yaw, offset=0.2, wheel_r=0.25, track=0.3):
        self.cx, self.cy, self.yaw = x, y, yaw
        self.left = self.right = 0.0
        self.offset, self.wheel_r, self.track = offset, wheel_r, track
        self.rotated = 0.0
        self._lock = threading.Lock()
        self._t = time.monotonic()
        self._alive = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self._alive:
            time.sleep(0.005)
            with self._lock:
                now = time.monotonic()
                dt, self._t = now - self._t, now
                v = (self.left + self.right) / 2 * self.wheel_r
                w = (self.right - self.left) / self.track * self.wheel_r
                self.cx += v * math.cos(self.yaw) * dt
                self.cy += v * math.sin(self.yaw) * dt
                self.yaw += w * dt
                self.rotated += abs(w * dt)

    def get_pose(self):
        with self._lock:
            return (
                self.cx + self.offset * math.cos(self.yaw),
                self.cy + self.offset * math.sin(self.yaw),
                math.atan2(math.sin(self.yaw), math.cos(self.yaw)),
            )

    def read_proximity(self):
        return False, 0.0

    def set_velocity(self, left, right):
        with self._lock:
            self.left, self.right = left, right

    def stop_wheels(self):
        self.set_velocity(0.0, 0.0)

    def close(self):
        self._alive = False


def test_target_right_behind_robot_does_not_spin():
    driver = _DiffDriveModel(0.88, 1.5, 0.0)
    nav = RobotNavigator('R', driver, config=replace(CONFIG.navigation, move_timeout_sec=8.0))
    t0 = time.monotonic()
    try:
        assert nav.move_to_point(0.8, 1.5)
    finally:
        driver.close()
    assert time.monotonic() - t0 < 4.0
    assert driver.rotated < math.pi


def test_far_target_is_still_reached_precisely():
    driver = _DiffDriveModel(0.3, 1.5, math.pi)
    nav = RobotNavigator('R', driver, config=replace(CONFIG.navigation, move_timeout_sec=15.0))
    try:
        assert nav.move_to_point(0.8, 1.5)
        x, y, _ = driver.get_pose()
    finally:
        driver.close()
    assert math.hypot(x - 0.8, y - 1.5) < CONFIG.navigation.stop_dist_m + 0.02


class _WallAhead(_DiffDriveModel):

    def read_proximity(self):
        return True, 0.2


def test_obstacle_gives_up_after_max_attempts():
    driver = _WallAhead(0.0, 0.0, 0.0)
    cfg = replace(CONFIG.navigation, move_timeout_sec=60.0, max_obstacle_attempts=2)
    nav = RobotNavigator('R', driver, config=cfg)
    t0 = time.monotonic()
    try:
        assert not nav.move_to_point(2.0, 0.0)
    finally:
        driver.close()
    assert nav.last_failure == 'obstacle'
    assert nav.last_obstacle_attempts == 2
    assert time.monotonic() - t0 < 30.0
