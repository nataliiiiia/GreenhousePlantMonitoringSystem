from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

import grpc

from greenhouse.auth import TokenRegistry, principal_from_context
from greenhouse.config import CONFIG
from greenhouse.domain.models import BoundingBox, DiagnosisRecord, MissionStatus, TelemetrySnapshot
from greenhouse.security import ID_RULE, is_valid_id, is_valid_mission_id
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2, greenhouse_pb2_grpc

from .aisles import AisleRegistry
from .commands import CommandBus
from .coordinator import FleetCoordinator
from .image_store import ImageStore

logger = logging.getLogger(__name__)

_OUTCOMES = {
    greenhouse_pb2.MISSION_COMPLETED: MissionStatus.COMPLETED,
    greenhouse_pb2.MISSION_PARTIAL: MissionStatus.PARTIAL,
    greenhouse_pb2.MISSION_FAILED: MissionStatus.FAILED,
}


def _snapshot(telemetry: greenhouse_pb2.TelemetryData) -> TelemetrySnapshot:
    return TelemetrySnapshot(
        robot_id=telemetry.robot_id,
        x=telemetry.x,
        y=telemetry.y,
        theta=telemetry.theta,
        battery_level=telemetry.battery_level,
        cv_status=int(telemetry.cv_status),
        wifi_signal_dbm=telemetry.wifi_signal_dbm,
        timestamp_ms=telemetry.timestamp_ms,
    )


class GreenhouseDispatcherServicer(greenhouse_pb2_grpc.GreenhouseDispatcherServicer):

    def __init__(
        self,
        graph_repo: GraphRepository,
        db_repo: ServerDatabase,
        low_battery_threshold: float = CONFIG.navigation.low_battery_threshold,
        command_bus: CommandBus | None = None,
        aisles: AisleRegistry | None = None,
        captures_dir: Path | None = None,
        auth: TokenRegistry | None = None,
    ) -> None:
        
        self._graph_repo = graph_repo
        self._auth = auth
        self._db_repo = db_repo
        self._bus = command_bus or CommandBus()
        self._aisles = aisles or AisleRegistry()
        self._images = ImageStore(captures_dir)
        self._fleet = FleetCoordinator(
            db_repo, graph_repo, self._bus, self._aisles, low_battery_threshold
        )

    def _require_robot_id(self, robot_id: str, context: grpc.ServicerContext) -> None:
        if not is_valid_id(robot_id):
            context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                f'Invalid robot_id {robot_id[:80]!r}: {ID_RULE}',
            )
        if self._auth is None:
            return
        
        principal = principal_from_context(self._auth, context)
        if principal is None:
            context.abort(grpc.StatusCode.UNAUTHENTICATED, 'Потрібен дійсний токен')

        if not principal.is_operator and principal.name != robot_id:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, f"Токен не дає права діяти від імені {robot_id[:80]}")

    def StopRobot(
        self,
        request: greenhouse_pb2.StopRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.StopResponse:
        self._require_robot_id(request.robot_id, context)
        delivered, error = self._fleet.emergency_stop(request.robot_id, request.reason[:200])
        return greenhouse_pb2.StopResponse(delivered=delivered, error_message=error)

    def ReturnToBase(
        self,
        request: greenhouse_pb2.ReturnToBaseRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.ReturnToBaseResponse:
        
        self._require_robot_id(request.robot_id, context)
        delivered, base_node = self._fleet.return_to_base(request.robot_id)
        return greenhouse_pb2.ReturnToBaseResponse(
            accepted=True,
            delivered=delivered,
            base_node_id=base_node,
            error_message='' if delivered else 'Roboplatform offline',
        )

    def AssignRoute(
        self,
        request: greenhouse_pb2.RouteRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.RouteResponse:
        self._require_robot_id(request.robot_id, context)
        if not is_valid_mission_id(request.mission_id):
            return greenhouse_pb2.RouteResponse(
                accepted=False,
                error_message='Invalid mission_id',
                mission_id=request.mission_id[:128],
            )
        if request.mission_id.startswith(('STOP:', 'DONE:', 'RTB:')):
            return greenhouse_pb2.RouteResponse(
                accepted=False,
                error_message=(''),
                mission_id=request.mission_id,
            )
        try:
            error = self._fleet.assign_route(
                request.robot_id,
                request.mission_id,
                list(request.target_node_ids),
                request.priority,
            )
        except Exception as exc:
            context.abort(grpc.StatusCode.INTERNAL, f'Could not load the graph: {exc}')

        return greenhouse_pb2.RouteResponse(
            accepted=error is None, error_message=error or '', mission_id=request.mission_id
        )

    def ReportMissionResult(
        self,
        request: greenhouse_pb2.MissionResultRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.MissionResultResponse:
        self._require_robot_id(request.robot_id, context)
        status = _OUTCOMES.get(request.outcome)
        if not is_valid_mission_id(request.mission_id) or status is None:
            return greenhouse_pb2.MissionResultResponse(
                accepted=False,
                error_message='robot_id, mission_id are required',
            )
        
        error = self._fleet.record_mission_result(
            robot_id=request.robot_id,
            mission_id=request.mission_id,
            status=status,
            scanned=list(request.scanned_node_ids),
            skipped={s.node_id[:64]: s.reason[:300] for s in request.skipped},
            returned_to_start=request.returned_to_start,
        )
        return greenhouse_pb2.MissionResultResponse(accepted=error is None, error_message=error or '')

    def ReportEvent(
        self,
        request: greenhouse_pb2.RobotEvent,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.RobotEventResponse:
        
        self._require_robot_id(request.robot_id, context)
        if not request.message:
            return greenhouse_pb2.RobotEventResponse(accepted=False)
        level = request.level if request.level in ('INFO', 'WARN', 'ERROR') else 'INFO'
        self._fleet.record_event(request.robot_id, request.message[:500], level)
        return greenhouse_pb2.RobotEventResponse(accepted=True)

    def SyncDiagnoses(
        self,
        request: greenhouse_pb2.SyncDiagnosesRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.SyncDiagnosesResponse:
        
        self._require_robot_id(request.robot_id, context)
        records = []
        rejected = 0
        for rec in request.records:
            if (
                not is_valid_id(rec.plant_id)
                or not 0.0 <= rec.confidence <= 1.0
                or not rec.disease_class
                or len(rec.disease_class) > 100
            ):
                rejected += 1
                continue
            records.append(self._to_record(request.robot_id, rec))
        if rejected:
            logger.warning('[%s] Rejected %d of invalid diagnoses', request.robot_id, rejected)

        try:
            inserted_count = self._fleet.save_diagnoses(request.robot_id, records)
        except sqlite3.Error as exc:
            logger.exception('Diagnosis sync error %s', request.robot_id)
            return greenhouse_pb2.SyncDiagnosesResponse(
                success=False,
                synced_count=0,
                error_message=f'DB error: {exc}',
            )

        logger.info(
            '[SyncDiagnoses] Received %d, saved new %d inputs from %s',
            len(records),
            inserted_count,
            request.robot_id,
        )
        return greenhouse_pb2.SyncDiagnosesResponse(
            success=True,
            synced_count=len(records),
            error_message='',
        )

    def _to_record(self, robot_id: str, rec: greenhouse_pb2.DiagnosisRecord) -> DiagnosisRecord:
        image_path = rec.image_path
        if rec.image_jpeg:
            image_path = self._images.save(robot_id, rec.plant_id, rec.timestamp_ms, rec.image_jpeg)
        elif image_path and not self._images.accepts_path(image_path):
            logger.warning(
                '[%s] Rejected image_path %s: %r',
                robot_id,
                rec.plant_id,
                image_path[:200],
            )
            image_path = ''

        return DiagnosisRecord(
            robot_id=robot_id,
            plant_id=rec.plant_id,
            timestamp_ms=rec.timestamp_ms,
            disease_class=rec.disease_class,
            confidence=rec.confidence,
            image_path=image_path,
            detections=tuple(
                BoundingBox(x_min=b.x_min, y_min=b.y_min, x_max=b.x_max, y_max=b.y_max)
                for b in rec.detections
            )
        )

    def ReserveAisles(
        self,
        request: greenhouse_pb2.AisleRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.AisleResponse:
        self._require_robot_id(request.robot_id, context)
        aisle_ids = list(request.aisle_ids)
        if len(aisle_ids) > 64 or not all(is_valid_id(a) for a in aisle_ids):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, f'Invalid ID runs: {ID_RULE}')
        granted, aisle, holder = self._aisles.reserve(request.robot_id, aisle_ids)
        return greenhouse_pb2.AisleResponse(
            granted=granted, blocked_aisle_id=aisle, holder_robot_id=holder
        )

    def GetGraph(
        self,
        request: greenhouse_pb2.GraphRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.GraphResponse:
        self._require_robot_id(request.robot_id, context)
        graph = self._graph_repo.load_if_changed()
        return greenhouse_pb2.GraphResponse(graph_json=json.dumps(graph.to_dict(), ensure_ascii=False))

    def GetFleetPoses(
        self,
        request: greenhouse_pb2.FleetPosesRequest,
        context: grpc.ServicerContext,
    ) -> greenhouse_pb2.FleetPosesResponse:
        self._require_robot_id(request.robot_id, context)
        return greenhouse_pb2.FleetPosesResponse(
            robots=[
                greenhouse_pb2.RobotPose(
                    robot_id=r.robot_id, x=r.x, y=r.y, theta=r.theta, timestamp_ms=r.timestamp_ms
                )
                for r in self._fleet.fleet_poses(except_robot=request.robot_id)
            ]
        )

    def StreamTelemetry(
        self,
        request_iterator: Iterator[greenhouse_pb2.TelemetryData],
        context: grpc.ServicerContext,
    ) -> Iterator[greenhouse_pb2.ControlCommand]:
        
        first = next(request_iterator, None)
        if first is None:
            return
        self._require_robot_id(first.robot_id, context)
        robot_id = first.robot_id
        q = self._bus.register(robot_id)
        logger.info('[%s] Telemetry stream is opened', robot_id)

        def _reader() -> None:
            def _safe_handle(telemetry: greenhouse_pb2.TelemetryData) -> None:
                try:
                    self._handle_telemetry(telemetry, q)
                except Exception:
                    logger.exception('[%s] Error', robot_id)

            try:
                _safe_handle(first)
                for telemetry in request_iterator:
                    if telemetry.robot_id != robot_id:
                        continue
                    _safe_handle(telemetry)
            except grpc.RpcError:
                pass
            except Exception:
                logger.exception('[%s] Telemetry stream died', robot_id)
            finally:
                q.put(None)

        threading.Thread(target=_reader, name=f'telemetry-{robot_id}', daemon=True).start()

        try:
            while context.is_active():
                try:
                    cmd = q.get(timeout=1.0)
                except queue.Empty:
                    continue
                if cmd is None:
                    break
                yield cmd
        finally:
            self._bus.unregister(robot_id, q)
            logger.info('[%s] Telemetry stream is closed', robot_id)

    def _handle_telemetry(self, telemetry: greenhouse_pb2.TelemetryData, q: queue.Queue) -> None:
        q.put(self._fleet.on_telemetry(_snapshot(telemetry), set(telemetry.active_mission_ids)))
 