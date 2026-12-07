from __future__ import annotations

import logging
import math
import time

from greenhouse.config import CONFIG

from .driver import RobotDriver
from .navigator import RobotNavigator
from .ports import DiagnosisBuffer, DiagnosisUploader, PlantClassifier

logger = logging.getLogger(__name__)


class PlantScanner:
    def __init__(
        self,
        robot_id: str,
        driver: RobotDriver,
        navigator: RobotNavigator,
        classifier: PlantClassifier,
        buffer: DiagnosisBuffer,
        uploader: DiagnosisUploader,
    ) -> None:
        self._robot_id = robot_id
        self._driver = driver
        self._navigator = navigator
        self._classifier = classifier
        self._buffer = buffer
        self._uploader = uploader

    def scan(self, plant_id: str, plant_x: float, plant_y: float) -> str | None:
        cur_x, cur_y, _ = self._driver.get_pose()
        dist_to_plant = math.hypot(plant_x - cur_x, plant_y - cur_y)
        max_dist = CONFIG.navigation.max_scan_dist_m

        if dist_to_plant > max_dist:
            logger.warning(
                '[%s][Сканування] Пропущено %s: дистанція %.2f м > %.2f м.',
                self._robot_id,
                plant_id,
                dist_to_plant,
                max_dist,
            )
            return f'задалеко для сканування ({dist_to_plant:.2f} м > {max_dist:.2f} м)'

        self._navigator.turn_left_side_to(plant_x, plant_y)
        time.sleep(0.5)

        try:
            frame_rgb = self._driver.capture_rgb_frame()
            record = self._classifier.analyze(self._robot_id, plant_id, frame_rgb)
            self._buffer.add(record)
        except Exception as exc:
            logger.exception('[%s][Сканування] Помилка сканування %s.', self._robot_id, plant_id)
            return f'помилка сканування: {exc}'
        
        self._uploader.sync_buffer(self._robot_id, self._buffer)
        return None
