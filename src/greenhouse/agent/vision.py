from __future__ import annotations

import logging
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from greenhouse.config import CONFIG, PROJECT_ROOT, VisionConfig
from greenhouse.domain.models import BoundingBox, DiagnosisRecord

logger = logging.getLogger(__name__)


class PlantVisionAnalyzer:

    def __init__(
        self,
        model_path: Path | None = None,
        captures_dir: Path | None = None,
        config: VisionConfig = CONFIG.vision,
    ) -> None:
        
        self._model_path = model_path or CONFIG.paths.model_path
        self._captures_dir = captures_dir or CONFIG.paths.agent_captures_dir
        self._cfg = config

        self._captures_dir.mkdir(parents=True, exist_ok=True)
        self._model = YOLO(str(self._model_path))

    def analyze(
        self,
        robot_id: str,
        plant_id: str,
        img_rgb: np.ndarray,
    ) -> DiagnosisRecord:
        
        img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
        results = self._model(img_bgr)[0]

        detections: list[BoundingBox] = []
        disease_candidates: list[tuple[str, float]] = []

        for row in results.boxes.data.tolist():
            x_min, y_min, x_max, y_max, conf, cls_idx = row
            if conf <= self._cfg.conf_threshold:
                continue

            name = str(self._model.names[int(cls_idx)])
            conf_f = float(conf)

            disease_candidates.append((name, conf_f))

            detections.append(
                BoundingBox(
                    x_min=float(x_min),
                    y_min=float(y_min),
                    x_max=float(x_max),
                    y_max=float(y_max),
                )
            )
            cv2.rectangle(
                img_bgr,
                (int(x_min), int(y_min)),
                (int(x_max), int(y_max)),
                (0, 0, 255),
                2,
            )
            cv2.putText(
                img_bgr,
                f"{name} ({conf_f * 100:.1f}%)",
                (int(x_min), max(15, int(y_min) - 10)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 0, 255),
                1,
            )

        if disease_candidates:
            best_disease, best_conf = max(disease_candidates, key=lambda item: item[1])
        else:
            best_disease = self._cfg.no_detection_label
            best_conf = 0.0

        ts_ms = int(time.time() * 1000)
        abs_img_path = self._captures_dir / f"{robot_id}_{plant_id}_{ts_ms}.jpg"
        cv2.imwrite(str(abs_img_path), img_bgr)

        try:
            stored_path = abs_img_path.relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            stored_path = abs_img_path.as_posix()

        return DiagnosisRecord(
            robot_id=robot_id,
            plant_id=plant_id,
            timestamp_ms=ts_ms,
            disease_class=best_disease,
            confidence=best_conf,
            image_path=stored_path,
            detections=tuple(detections),
        )
    