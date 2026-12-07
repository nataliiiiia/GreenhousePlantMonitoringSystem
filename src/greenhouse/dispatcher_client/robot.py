from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

import grpc

from greenhouse.config import CONFIG
from greenhouse.domain.models import GreenhouseGraph, MissionResult
from greenhouse.security import safe_image_path
from greenhouse.storage import RobotBufferRepository
from proto import greenhouse_pb2

from .base import DispatcherConnection
from .telemetry import TelemetryLink

logger = logging.getLogger(__name__)


def _read_local_image(raw_path: str, captures_dir: Path) -> bytes:
    path = safe_image_path(raw_path, captures_dir)
    if path is None or not path.is_file():
        return b''
    try:
        data = path.read_bytes()
    except OSError:
        logger.warning('Не вдалося прочитати знімок %s', path)
        return b''
    if len(data) > CONFIG.grpc.max_image_bytes:
        logger.warning('Знімок %s завеликий (%d байт), відправляю діагноз без нього', path, len(data))
        return b''
    return data


def _delete_local_image(raw_path: str, captures_dir: Path) -> None:
    path = safe_image_path(raw_path, captures_dir)
    if path is not None:
        path.unlink(missing_ok=True)


class RobotClient(DispatcherConnection):
    def __init__(
        self,
        server_addr: str = CONFIG.grpc.client_target,
        timeout_sec: float = CONFIG.grpc.rpc_timeout_sec,
        agent_captures_dir: Path | None = None,
        token: str = '',
        tls_ca: str = CONFIG.grpc.tls_ca,
        tls_server_name: str = CONFIG.grpc.tls_server_name,
    ) -> None:
        super().__init__(server_addr, timeout_sec, token, tls_ca, tls_server_name)
        self._agent_captures_dir = agent_captures_dir or CONFIG.paths.agent_captures_dir

    def sync_buffer(self, robot_id: str, buffer_repo: RobotBufferRepository) -> int:
        pending = buffer_repo.fetch_all()
        sent = 0
        while pending:
            batch, images, size = [], [], 0
            for row_id, rec in pending:
                image = _read_local_image(rec.image_path, self._agent_captures_dir)
                if batch and size + len(image) > CONFIG.grpc.sync_batch_bytes:
                    break
                batch.append((row_id, rec))
                images.append(image)
                size += len(image)
            pending = pending[len(batch):]
            synced = self._send_batch(robot_id, buffer_repo, batch, images)
            if synced is None:
                break
            sent += synced
        return sent

    def _send_batch(self, robot_id, buffer_repo, batch, images) -> int | None:
        pb_records = [
            greenhouse_pb2.DiagnosisRecord(
                plant_id=rec.plant_id,
                timestamp_ms=rec.timestamp_ms,
                disease_class=rec.disease_class,
                confidence=rec.confidence,
                image_path=rec.image_path,
                image_jpeg=image,
                detections=[
                    greenhouse_pb2.BoundingBox(
                        x_min=b.x_min,
                        y_min=b.y_min,
                        x_max=b.x_max,
                        y_max=b.y_max,
                    )
                    for b in rec.detections
                ],
            )
            for (_, rec), image in zip(batch, images)
        ]

        try:
            resp = self._stub.SyncDiagnoses(
                greenhouse_pb2.SyncDiagnosesRequest(robot_id=robot_id, records=pb_records),
                timeout=self._timeout,
            )
        except grpc.RpcError as exc:
            logger.warning(
                "[%s][Offline] Немає зв'язку з сервером (%s). Дані збережено в %s.",
                robot_id,
                exc.code().name,
                buffer_repo.db_path.name,
            )
            return None
        if not resp.success:
            logger.warning('[%s][gRPC] Сервер повернув помилку: %s', robot_id, resp.error_message)
            return None
        buffer_repo.delete_by_ids([row_id for row_id, _ in batch])
        for _, rec in batch:
            _delete_local_image(rec.image_path, self._agent_captures_dir)
        logger.info('[%s][gRPC] Синхронізовано %d записів із сервером.', robot_id, resp.synced_count)
        return int(resp.synced_count)

    def report_event(self, robot_id: str, message: str, level: str = 'WARN') -> bool:
        try:
            resp = self._stub.ReportEvent(
                greenhouse_pb2.RobotEvent(
                    robot_id=robot_id,
                    level=level,
                    message=message,
                    timestamp_ms=int(time.time() * 1000),
                ),
                timeout=self._timeout,
            )
            return bool(resp.accepted)
        except grpc.RpcError as exc:
            logger.warning('[%s] Не вдалося надіслати подію (%s): %s', robot_id, exc.code().name, message)
            return False

    def report_mission_result(self, robot_id: str, mission_id: str, result: MissionResult) -> bool:
        outcome = {
            'COMPLETED': greenhouse_pb2.MISSION_COMPLETED,
            'PARTIAL': greenhouse_pb2.MISSION_PARTIAL,
            'FAILED': greenhouse_pb2.MISSION_FAILED,
        }.get(result.status)
        if outcome is None:
            return False
        try:
            resp = self._stub.ReportMissionResult(
                greenhouse_pb2.MissionResultRequest(
                    robot_id=robot_id,
                    mission_id=mission_id,
                    outcome=outcome,
                    scanned_node_ids=result.scanned,
                    skipped=[
                        greenhouse_pb2.SkippedTarget(node_id=node, reason=reason)
                        for node, reason in result.skipped.items()
                    ],
                    returned_to_start=result.returned_to_start,
                ),
                timeout=self._timeout,
            )
        except grpc.RpcError as exc:
            logger.warning(
                '[%s] Не вдалося надіслати результат місії %s (%s).',
                robot_id,
                mission_id,
                exc.code().name,
            )
            return False
        if not resp.accepted:
            logger.warning('[%s] Диспетчер відхилив результат місії: %s', robot_id, resp.error_message)
        return bool(resp.accepted)

    def reserve_aisles(self, robot_id: str, aisle_ids: list[str]) -> tuple[bool | None, str, str]:
        try:
            resp = self._stub.ReserveAisles(
                greenhouse_pb2.AisleRequest(robot_id=robot_id, aisle_ids=aisle_ids),
                timeout=self._timeout,
            )
        except grpc.RpcError as exc:
            logger.warning('[%s] Не вдалося забронювати проходи (%s).', robot_id, exc.code().name)
            return None, '', ''
        return bool(resp.granted), resp.blocked_aisle_id, resp.holder_robot_id

    def get_fleet_poses(self, robot_id: str) -> list[tuple[str, float, float]]:
        try:
            resp = self._stub.GetFleetPoses(
                greenhouse_pb2.FleetPosesRequest(robot_id=robot_id),
                timeout=min(self._timeout, 1.0),
            )
        except grpc.RpcError:
            return []
        return [(r.robot_id, r.x, r.y) for r in resp.robots]

    def fetch_graph(self, robot_id: str) -> GreenhouseGraph | None:
        try:
            resp = self._stub.GetGraph(greenhouse_pb2.GraphRequest(robot_id=robot_id), timeout=self._timeout)
            return GreenhouseGraph.from_dict(json.loads(resp.graph_json))
        except grpc.RpcError as exc:
            logger.warning('[%s] Не вдалося отримати карту з сервера (%s)', robot_id, exc.code().name)
        except (ValueError, KeyError, TypeError):
            logger.exception('[%s] Сервер надіслав некоректну карту', robot_id)
        return None

    def start_telemetry_loop(
        self,
        robot_id: str,
        get_pose: Callable[[], tuple[float, float, float]],
        get_cv_status: Callable[[], int],
        on_start_mission: Callable[[str, list[str]], None],
        on_stop: Callable[[], None],
        shutdown_event: threading.Event,
        on_return_to_base: Callable[[str, str], None],
        on_link_lost: Callable[[], None] | None = None,
        link_timeout_sec: float = CONFIG.navigation.link_timeout_sec,
        get_active_mission_ids: Callable[[], list[str]] | None = None,
        get_battery: Callable[[], float] | None = None,
    ) -> threading.Thread:
        
        link = TelemetryLink(
            stub=self._stub,
            robot_id=robot_id,
            get_pose=get_pose,
            get_cv_status=get_cv_status,
            on_start_mission=on_start_mission,
            on_stop=on_stop,
            on_return_to_base=on_return_to_base,
            shutdown_event=shutdown_event,
            on_link_lost=on_link_lost,
            link_timeout_sec=link_timeout_sec,
            get_active_mission_ids=get_active_mission_ids,
            get_battery=get_battery,
        )
        return link.start()
