from __future__ import annotations

import logging
import time

import grpc

from proto import greenhouse_pb2

from .base import DispatcherConnection

logger = logging.getLogger(__name__)


class OperatorClient(DispatcherConnection):
    def assign_route(self, robot_id: str, target_plants: list[str], priority: int = 1) -> bool:
        try:
            resp = self._stub.AssignRoute(
                greenhouse_pb2.RouteRequest(
                    robot_id=robot_id,
                    target_node_ids=target_plants,
                    priority=priority,
                    mission_id=f'mission_{robot_id}_{int(time.time())}',
                ),
                timeout=self._timeout,
            )
            if not resp.accepted:
                logger.warning('[%s][gRPC] Маршрут відхилено: %s', robot_id, resp.error_message)
            return bool(resp.accepted)
        except grpc.RpcError as exc:
            logger.warning(
                '[%s][Offline] Сервер недоступний (%s).',
                robot_id,
                exc.code().name,
            )
            return False

    def stop_robot(self, robot_id: str, reason: str = 'operator') -> tuple[bool, str]:
        try:
            resp = self._stub.StopRobot(
                greenhouse_pb2.StopRequest(robot_id=robot_id, reason=reason),
                timeout=min(self._timeout, 1.0),
            )
            return bool(resp.delivered), resp.error_message
        except grpc.RpcError as exc:
            return False, f'Сервер керування недоступний, перевірте, чи його запущено (код {exc.code().name})'

    def return_to_base(self, robot_id: str) -> tuple[bool, bool, str]:
        try:
            resp = self._stub.ReturnToBase(
                greenhouse_pb2.ReturnToBaseRequest(robot_id=robot_id),
                timeout=self._timeout,
            )
        except grpc.RpcError as exc:
            return False, False, f'Сервер керування недоступний, перевірте, чи його запущено (код {exc.code().name})'
        if resp.delivered:
            return True, True, f'їде на стоянку ({resp.base_node_id})'
        return bool(resp.accepted), False, resp.error_message
