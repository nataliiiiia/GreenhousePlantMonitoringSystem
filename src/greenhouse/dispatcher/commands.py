from __future__ import annotations

import queue
import threading

from proto import greenhouse_pb2


class CommandBus:

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queues: dict[str, queue.Queue] = {}

    def register(self, robot_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            old = self._queues.get(robot_id)
            self._queues[robot_id] = q
        if old is not None:
            old.put(None)
        return q

    def unregister(self, robot_id: str, q: queue.Queue) -> None:
        with self._lock:
            if self._queues.get(robot_id) is q:
                del self._queues[robot_id]

    def is_connected(self, robot_id: str) -> bool:
        with self._lock:
            return robot_id in self._queues

    def push(self, robot_id: str, cmd: greenhouse_pb2.ControlCommand) -> bool:
        with self._lock:
            q = self._queues.get(robot_id)
        if q is None:
            return False
        q.put(cmd)
        return True


def stop_command(reason: str, now_ms: int) -> greenhouse_pb2.ControlCommand:
    return greenhouse_pb2.ControlCommand(
        command=greenhouse_pb2.COMMAND_EMERGENCY_STOP,
        message=reason or 'Stopped by operator',
        timestamp_ms=now_ms,
    )


def return_to_base_command(
    base_node: str, now_ms: int, reason: str, mission_id: str = ''
) -> greenhouse_pb2.ControlCommand:
    return greenhouse_pb2.ControlCommand(
        command=greenhouse_pb2.COMMAND_RETURN_TO_BASE,
        message=reason,
        timestamp_ms=now_ms,
        return_to_base=greenhouse_pb2.ReturnToBaseCommand(base_node_id=base_node, mission_id=mission_id),
    )


def start_mission_command(mission_id: str, targets: list[str], now_ms: int) -> greenhouse_pb2.ControlCommand:
    return greenhouse_pb2.ControlCommand(
        command=greenhouse_pb2.COMMAND_START_MISSION,
        message=f'Start mission {mission_id}',
        timestamp_ms=now_ms,
        start_mission=greenhouse_pb2.StartMission(mission_id=mission_id, target_node_ids=targets),
    )


def heartbeat_command(now_ms: int) -> greenhouse_pb2.ControlCommand:
    return greenhouse_pb2.ControlCommand(
        command=greenhouse_pb2.COMMAND_CONTINUE,
        message='OK',
        timestamp_ms=now_ms,
    )
