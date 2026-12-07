from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

NodeType = Literal['base', 'waypoint', 'plant']
VALID_NODE_TYPES: tuple[NodeType, ...] = ('base', 'waypoint', 'plant')


@dataclass
class GraphNode:
    node_id: str
    x: float
    y: float
    node_type: NodeType = 'waypoint'
    plant_x: float | None = None
    plant_y: float | None = None

    @property
    def effective_plant_x(self) -> float:
        return self.plant_x if self.plant_x is not None else self.x

    @property
    def effective_plant_y(self) -> float:
        return self.plant_y if self.plant_y is not None else self.y

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            'x': round(float(self.x), 3),
            'y': round(float(self.y), 3),
            'type': self.node_type,
        }
        if self.node_type == 'plant':
            data['plant_x'] = round(float(self.effective_plant_x), 3)
            data['plant_y'] = round(float(self.effective_plant_y), 3)
        return data

    @classmethod
    def from_dict(cls, node_id: str, raw: dict[str, Any]) -> GraphNode:
        raw_type = str(raw.get('type', 'waypoint'))
        node_type: NodeType = (
            raw_type if raw_type in VALID_NODE_TYPES else 'waypoint'  # type: ignore[assignment]
        )
        x = float(raw.get('x', 0.0))
        y = float(raw.get('y', 0.0))
        plant_x = float(raw['plant_x']) if 'plant_x' in raw and raw['plant_x'] is not None else None
        plant_y = float(raw['plant_y']) if 'plant_y' in raw and raw['plant_y'] is not None else None
        return cls(
            node_id=node_id,
            x=x,
            y=y,
            node_type=node_type,
            plant_x=plant_x,
            plant_y=plant_y,
        )


@dataclass
class GreenhouseGraph:
    nodes: dict[str, GraphNode] = field(default_factory=dict)
    edges: list[tuple[str, str]] = field(default_factory=list)

    @property
    def plant_ids(self) -> list[str]:
        return [nid for nid, node in self.nodes.items() if node.node_type == 'plant']

    def to_dict(self) -> dict[str, Any]:
        return {
            'nodes': {nid: node.to_dict() for nid, node in self.nodes.items()},
            'edges': [[u, v] for u, v in self.edges],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GreenhouseGraph:
        raw_nodes = raw.get('nodes', {})
        nodes = {
            str(nid): GraphNode.from_dict(str(nid), info)
            for nid, info in raw_nodes.items()
            if isinstance(info, dict)
        }
        edges: list[tuple[str, str]] = []
        for edge in raw.get('edges', []):
            if isinstance(edge, (list, tuple)) and len(edge) == 2:
                u, v = str(edge[0]), str(edge[1])
                if u in nodes and v in nodes and u != v:
                    edges.append((u, v))
        return cls(nodes=nodes, edges=edges)


@dataclass(frozen=True)
class EdgeDistance:
    edge_idx: int
    from_node: str
    to_node: str
    distance_m: float


@dataclass(frozen=True)
class BoundingBox:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def to_dict(self) -> dict[str, float]:
        return {
            'x_min': float(self.x_min),
            'y_min': float(self.y_min),
            'x_max': float(self.x_max),
            'y_max': float(self.y_max),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BoundingBox:
        return cls(
            x_min=float(raw['x_min']),
            y_min=float(raw['y_min']),
            x_max=float(raw['x_max']),
            y_max=float(raw['y_max']),
        )


@dataclass(frozen=True)
class DiagnosisRecord:
    robot_id: str
    plant_id: str
    timestamp_ms: int
    disease_class: str
    confidence: float
    image_path: str = ''
    detections: tuple[BoundingBox, ...] = ()
    source: str = 'server_db'


@dataclass(frozen=True)
class TelemetrySnapshot:
    robot_id: str
    x: float
    y: float
    theta: float
    battery_level: float
    cv_status: int
    wifi_signal_dbm: int
    timestamp_ms: int

class MissionStatus(StrEnum):

    ASSIGNED = 'ASSIGNED'
    RUNNING = 'RUNNING'
    RTB_REQUESTED = 'RTB_REQUESTED'
    RETURNING_TO_BASE = 'RETURNING_TO_BASE'
    COMPLETED = 'COMPLETED'
    PARTIAL = 'PARTIAL'
    FAILED = 'FAILED'
    STOPPED = 'STOPPED'
    CANCELLED = 'CANCELLED'
    INTERRUPTED = 'INTERRUPTED'
    AT_BASE = 'AT_BASE'
    RTB_FAILED = 'RTB_FAILED'


ACTIVE_MISSION_STATUSES = (
    MissionStatus.ASSIGNED,
    MissionStatus.RUNNING,
    MissionStatus.RTB_REQUESTED,
    MissionStatus.RETURNING_TO_BASE,
)
IN_PROGRESS_MISSION_STATUSES = (MissionStatus.RUNNING, MissionStatus.RETURNING_TO_BASE)

MissionOutcome = Literal[
    MissionStatus.COMPLETED, MissionStatus.PARTIAL, MissionStatus.FAILED, MissionStatus.STOPPED
]


@dataclass
class MissionResult:

    scanned: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    returned_to_start: bool = False
    stopped: bool = False

    def skip(self, node_id: str, reason: str) -> None:
        self.skipped.setdefault(node_id, reason)

    @property
    def status(self) -> MissionOutcome:
        if self.stopped:
            return MissionStatus.STOPPED
        if self.skipped and not self.scanned:
            return MissionStatus.FAILED
        if self.skipped or not self.returned_to_start:
            return MissionStatus.PARTIAL
        return MissionStatus.COMPLETED

    def to_dict(self) -> dict[str, Any]:
        return {
            'status': self.status,
            'scanned': list(self.scanned),
            'skipped': dict(self.skipped),
            'returned_to_start': self.returned_to_start,
        }
