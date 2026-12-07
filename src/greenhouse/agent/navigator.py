from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable

from greenhouse.config import CONFIG, NavigationConfig

from .driver import RobotDriver

logger = logging.getLogger(__name__)


class RobotNavigator:

    def __init__(
        self,
        robot_id: str,
        driver: RobotDriver,
        config: NavigationConfig = CONFIG.navigation,
        stop_event: threading.Event | None = None,
        fleet_poses: Callable[[], list[tuple[str, float, float]]] | None = None,
    ) -> None:
        self._robot_id = robot_id
        self._fleet_poses = fleet_poses
        self._poses_cache: tuple[float, list[tuple[str, float, float]]] = (-math.inf, [])
        self._driver = driver
        self._cfg = config
        self._stop_event = stop_event
        self._turn_dir = 1.0
        self.last_failure: str | None = None
        self.last_obstacle_attempts = 0

    def _is_stopped(self) -> bool:
        return self._stop_event is not None and self._stop_event.is_set()

    def _rotate_by_angle(self, delta_rad: float, direction: float) -> bool:
        _, _, start_yaw = self._driver.get_pose()
        target_yaw = math.atan2(
            math.sin(start_yaw + direction * delta_rad),
            math.cos(start_yaw + direction * delta_rad),
        )
        t_start = time.monotonic()
        while time.monotonic() - t_start < 3.5:
            if self._is_stopped():
                self._driver.stop_wheels()
                return False
            _, _, cur_yaw = self._driver.get_pose()
            err = math.atan2(math.sin(target_yaw - cur_yaw), math.cos(target_yaw - cur_yaw))
            if abs(err) < 0.06:
                self._driver.stop_wheels()
                return True
            if direction > 0:
                self._driver.set_velocity(-self._cfg.turn_speed, self._cfg.turn_speed)
            else:
                self._driver.set_velocity(self._cfg.turn_speed, -self._cfg.turn_speed)
            time.sleep(0.05)

        self._driver.stop_wheels()
        return False

    def _other_robots(self) -> list[tuple[str, float, float]]:
        if self._fleet_poses is None:
            return []
        fetched_at, poses = self._poses_cache
        now = time.monotonic()
        if now - fetched_at > 0.5:
            try:
                poses = self._fleet_poses()
            except Exception:
                logger.exception('[%s] Не вдалося отримати позиції інших робоплатформ.', self._robot_id)
                poses = []
            self._poses_cache = (now, poses)
        return poses

    def robot_ahead(self) -> str | None:
        x, y, raw_yaw = self._driver.get_pose()
        yaw = raw_yaw + self._cfg.yaw_offset
        for rid, ox, oy in self._other_robots():
            if math.hypot(ox - x, oy - y) > self._cfg.robot_detect_radius_m:
                continue
            bearing = math.atan2(oy - y, ox - x)
            if abs(math.atan2(math.sin(bearing - yaw), math.cos(bearing - yaw))) < math.radians(70):
                return rid
        return None

    def _wait_for_robot(self, other_id: str) -> bool:
        self._driver.stop_wheels()
        logger.info(
            '[%s][Навігація] Попереду робоплатформа %s.',
            self._robot_id,
            other_id
        )
        deadline = time.monotonic() + self._cfg.robot_yield_wait_sec
        while time.monotonic() < deadline:
            if self._is_stopped():
                return False
            detected, dist = self._driver.read_proximity()
            if not (detected and dist < self._cfg.obstacle_dist_m):
                return True
            time.sleep(0.2)
        return False

    def avoid_obstacle_step(self, dist: float) -> None:
        self._driver.stop_wheels()
        logger.warning(
            '[%s][Навігація] Перешкода на %.2f м.',
            self._robot_id,
            dist
        )
        time.sleep(0.25)

        turned = self._rotate_by_angle(math.radians(32.5), self._turn_dir)
        detected, new_dist = self._driver.read_proximity()
        if not turned or (detected and new_dist < self._cfg.obstacle_dist_m):
            self._turn_dir *= -1.0
            self._rotate_by_angle(math.radians(47.5), self._turn_dir)

        sx, sy, _ = self._driver.get_pose()
        t_move = time.monotonic()
        while time.monotonic() - t_move < 2.0:
            if self._is_stopped():
                break
            
            detected, new_dist = self._driver.read_proximity()
            if detected and new_dist < self._cfg.obstacle_dist_m:
                break
            cx, cy, _ = self._driver.get_pose()
            if math.hypot(cx - sx, cy - sy) >= self._cfg.bypass_step_m:
                break
            self._driver.set_velocity(self._cfg.wheel_speed * 0.7, self._cfg.wheel_speed * 0.7)
            time.sleep(0.05)

        self._driver.stop_wheels()

    def move_to_point(self, target_x: float, target_y: float) -> bool:
        t_start = time.monotonic()
        last_log = 0.0
        best_distance = math.inf
        spin_since_progress = 0.0
        prev_yaw: float | None = None
        self.last_failure = None
        self.last_obstacle_attempts = 0
        obstacle_attempts = 0
        dist_at_last_attempt = math.inf
        yielded_to: set[str] = set()

        while time.monotonic() - t_start < self._cfg.move_timeout_sec:
            if self._is_stopped():
                self._driver.stop_wheels()
                self.last_failure = 'stopped'
                return False

            detected, dist = self._driver.read_proximity()
            if detected and dist < self._cfg.obstacle_dist_m:
                other = self.robot_ahead()
                if other and other not in yielded_to and self._robot_id > other:
                    waited_from = time.monotonic()
                    cleared = self._wait_for_robot(other)
                    t_start += time.monotonic() - waited_from
                    if self._is_stopped():
                        continue
                    if cleared:
                        continue
                    yielded_to.add(other)
                px, py, _ = self._driver.get_pose()
                dist_to_target = math.hypot(target_x - px, target_y - py)
                if dist_to_target < dist_at_last_attempt - self._cfg.obstacle_progress_reset_m:
                    obstacle_attempts = 0
                dist_at_last_attempt = min(dist_at_last_attempt, dist_to_target)
                if obstacle_attempts >= self._cfg.max_obstacle_attempts:
                    self._driver.stop_wheels()
                    self.last_failure = 'obstacle'
                    self.last_obstacle_attempts = obstacle_attempts
                    logger.warning(
                        '[%s][Навігація] Перешкода на шляху до точки (%.2f, %.2f), точку пропущено.',
                        self._robot_id,
                        target_x,
                        target_y,
                    )
                    return False
                obstacle_attempts += 1
                self.avoid_obstacle_step(dist)
                continue

            x, y, raw_yaw = self._driver.get_pose()
            yaw = raw_yaw + self._cfg.yaw_offset

            dx = target_x - x
            dy = target_y - y
            distance = math.hypot(dx, dy)

            if distance < self._cfg.stop_dist_m:
                self._driver.stop_wheels()
                logger.info(
                    '[%s][Навігація] Досягнуто точки (%.2f, %.2f)',
                    self._robot_id,
                    target_x,
                    target_y,
                )
                return True

            target_angle = math.atan2(dy, dx)
            angle_err = math.atan2(
                math.sin(target_angle - yaw),
                math.cos(target_angle - yaw),
            )

            now = time.monotonic()
            if now - last_log > 0.5:
                logger.debug(
                    '[%s] pos=(%.2f, %.2f) -> target=(%.2f, %.2f) | dist=%.2f | err=%.0f°',
                    self._robot_id,
                    x,
                    y,
                    target_x,
                    target_y,
                    distance,
                    math.degrees(angle_err),
                )
                last_log = now

            if distance < best_distance - 0.02:
                best_distance = distance
                spin_since_progress = 0.0
            elif prev_yaw is not None:
                spin_since_progress += abs(math.atan2(math.sin(yaw - prev_yaw), math.cos(yaw - prev_yaw)))
            prev_yaw = yaw
            if spin_since_progress > self._cfg.max_spin_without_progress_rad:
                self._driver.stop_wheels()
                logger.error('[%s][Навігація]Рух скасовано.', self._robot_id)
                self.last_failure = 'spin'
                return False

            if distance < self._cfg.near_dist_m:
                if abs(angle_err) > self._cfg.near_max_angle_rad:
                    self._driver.stop_wheels()
                    logger.info(
                        '[%s][Навігація] Точку (%.2f, %.2f) досягнуто з допуском %.2f м.',
                        self._robot_id,
                        target_x,
                        target_y,
                        distance,
                    )
                    return True
                speed = self._cfg.wheel_speed * 0.5
                corr = max(-self._cfg.turn_speed, min(self._cfg.turn_speed, 0.8 * angle_err))
                self._driver.set_velocity(speed - corr, speed + corr)
            elif abs(angle_err) > 0.11:
                if angle_err > 0:
                    self._driver.set_velocity(-self._cfg.turn_speed, self._cfg.turn_speed)
                else:
                    self._driver.set_velocity(self._cfg.turn_speed, -self._cfg.turn_speed)
            else:
                corr = 0.4 * angle_err
                speed = self._cfg.wheel_speed
                self._driver.set_velocity(speed - corr, speed + corr)

            time.sleep(0.05)

        self._driver.stop_wheels()
        self.last_failure = 'timeout'
        logger.error(
            '[%s][Навігація] Таймаут (%.1f с) руху до точки (%.2f, %.2f).',
            self._robot_id,
            self._cfg.move_timeout_sec,
            target_x,
            target_y,
        )
        return False

    def turn_left_side_to(self, plant_x: float, plant_y: float) -> None:
        t_start = time.monotonic()
        while time.monotonic() - t_start < 6.0:
            if self._is_stopped():
                break
            x, y, raw_yaw = self._driver.get_pose()
            yaw = raw_yaw + self._cfg.yaw_offset

            angle_to_plant = math.atan2(plant_y - y, plant_x - x)
            target_yaw = angle_to_plant - math.pi / 2
            angle_err = math.atan2(
                math.sin(target_yaw - yaw),
                math.cos(target_yaw - yaw),
            )

            if abs(angle_err) < 0.05:
                break

            if angle_err > 0:
                self._driver.set_velocity(-self._cfg.turn_speed, self._cfg.turn_speed)
            else:
                self._driver.set_velocity(self._cfg.turn_speed, -self._cfg.turn_speed)
            time.sleep(0.05)

        self._driver.stop_wheels()
        