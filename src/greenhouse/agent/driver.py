from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import numpy as np

DRIVERS = ('sim', 'kinematic')


class RobotDriver(Protocol):

    def get_pose(self) -> tuple[float, float, float]:
        ...

    def reset_pose(self, x: float, y: float, theta: float) -> None:
        ...

    def read_proximity(self) -> tuple[bool, float]:
        ...

    def capture_rgb_frame(self) -> np.ndarray:
        ...

    def battery_level(self) -> float:
        ...

    def set_velocity(self, left: float, right: float) -> None:
        ...

    def stop_wheels(self) -> None: ...

    def halt(self) -> None:
        ...

    def resume(self) -> None:
        ...


def check_driver(driver: RobotDriver) -> list[str]:
    import numpy as np

    problems: list[str] = []
    pose = driver.get_pose()
    if len(pose) != 3 or not all(isinstance(v, (int, float)) for v in pose):
        problems.append(f'get_pose must return (x, y, yaw), got {pose!r}')
    detected, dist = driver.read_proximity()
    if not isinstance(detected, bool) or dist < 0:
        problems.append(f'read_proximity must return (bool, proximxty >= 0), got {(detected, dist)!r}')
    frame = driver.capture_rgb_frame()
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3:
        problems.append('capture_rgb_frame must return uint8 (height, width, 3)')
    level = driver.battery_level()
    if not 0.0 <= level <= 100.0:
        problems.append(f'battery_level above 0..100: {level}')
    return problems


def create_driver(kind: str, robot_id: str, **kwargs) -> RobotDriver:
    if kind == 'sim':
        from .sim_driver import CoppeliaSimDriver

        return CoppeliaSimDriver(robot_id=robot_id)
    if kind == 'kinematic':
        from .kinematic_driver import KinematicDriver

        return KinematicDriver(robot_id=robot_id, **kwargs)
    raise ValueError(f'Unknown driver {kind!r}')
