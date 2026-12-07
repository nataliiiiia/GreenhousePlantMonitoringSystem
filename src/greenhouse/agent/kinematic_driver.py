from __future__ import annotations

import math
import threading
import time

import numpy as np


class KinematicDriver:
    def __init__(
        self,
        robot_id: str,
        start: tuple[float, float, float] = (0.0, 0.0, 0.0),
        wheel_radius_m: float = 0.25,
        track_m: float = 0.3,
        time_scale: float = 1.0,
        obstacles: list[tuple[float, float, float]] | None = None,
        sensor_range_m: float = 1.0,
        battery_drain_per_min: float = 0.5,
    ) -> None:
        
        self.robot_id = robot_id
        self._x, self._y, self._theta = start
        self._r, self._track = wheel_radius_m, track_m
        self._scale = time_scale
        self._obstacles = list(obstacles or [])
        self._range = sensor_range_m
        self._drain = battery_drain_per_min
        self._left = self._right = 0.0
        self._halted = False
        self._battery = 100.0
        self._lock = threading.Lock()
        self._t = time.monotonic()

    def _advance_locked(self) -> None:
        now = time.monotonic()
        dt, self._t = (now - self._t) * self._scale, now
        self._battery = max(0.0, self._battery - self._drain * dt / 60.0)
        steps = max(1, math.ceil(dt / 0.005))
        h = dt / steps
        v = (self._left + self._right) / 2 * self._r
        w = (self._right - self._left) / self._track * self._r
        for _ in range(steps):
            self._x += v * math.cos(self._theta) * h
            self._y += v * math.sin(self._theta) * h
            self._theta += w * h
        self._theta = math.atan2(math.sin(self._theta), math.cos(self._theta))

    def get_pose(self) -> tuple[float, float, float]:
        with self._lock:
            self._advance_locked()
            return self._x, self._y, self._theta

    def reset_pose(self, x: float, y: float, theta: float) -> None:
        with self._lock:
            self._advance_locked()
            self._x, self._y, self._theta = x, y, theta

    def read_proximity(self) -> tuple[bool, float]:
        x, y, theta = self.get_pose()
        best = None
        for ox, oy, radius in self._obstacles:
            dist = math.hypot(ox - x, oy - y) - radius
            bearing = math.atan2(oy - y, ox - x)
            off = abs(math.atan2(math.sin(bearing - theta), math.cos(bearing - theta)))
            if 0 <= dist <= self._range and off <= math.radians(15):
                best = dist if best is None else min(best, dist)
        return (True, best) if best is not None else (False, 0.0)

    def capture_rgb_frame(self) -> np.ndarray:
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[..., 1] = 160
        return frame

    def battery_level(self) -> float:
        with self._lock:
            self._advance_locked()
            return self._battery

    def set_velocity(self, left: float, right: float) -> None:
        with self._lock:
            if self._halted:
                return
            self._advance_locked()
            self._left, self._right = left, right

    def stop_wheels(self) -> None:
        with self._lock:
            self._advance_locked()
            self._left = self._right = 0.0

    def halt(self) -> None:
        with self._lock:
            self._advance_locked()
            self._halted = True
            self._left = self._right = 0.0

    def resume(self) -> None:
        with self._lock:
            self._halted = False
