from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class CVServiceStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    CV_STATUS_UNSPECIFIED: _ClassVar[CVServiceStatus]
    CV_STATUS_IDLE: _ClassVar[CVServiceStatus]
    CV_STATUS_ANALYZING: _ClassVar[CVServiceStatus]
    CV_STATUS_ERROR: _ClassVar[CVServiceStatus]

class CommandType(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    COMMAND_UNSPECIFIED: _ClassVar[CommandType]
    COMMAND_CONTINUE: _ClassVar[CommandType]
    COMMAND_RETURN_TO_BASE: _ClassVar[CommandType]
    COMMAND_EMERGENCY_STOP: _ClassVar[CommandType]
    COMMAND_START_MISSION: _ClassVar[CommandType]

class MissionOutcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    MISSION_OUTCOME_UNSPECIFIED: _ClassVar[MissionOutcome]
    MISSION_COMPLETED: _ClassVar[MissionOutcome]
    MISSION_PARTIAL: _ClassVar[MissionOutcome]
    MISSION_FAILED: _ClassVar[MissionOutcome]
CV_STATUS_UNSPECIFIED: CVServiceStatus
CV_STATUS_IDLE: CVServiceStatus
CV_STATUS_ANALYZING: CVServiceStatus
CV_STATUS_ERROR: CVServiceStatus
COMMAND_UNSPECIFIED: CommandType
COMMAND_CONTINUE: CommandType
COMMAND_RETURN_TO_BASE: CommandType
COMMAND_EMERGENCY_STOP: CommandType
COMMAND_START_MISSION: CommandType
MISSION_OUTCOME_UNSPECIFIED: MissionOutcome
MISSION_COMPLETED: MissionOutcome
MISSION_PARTIAL: MissionOutcome
MISSION_FAILED: MissionOutcome

class RouteRequest(_message.Message):
    __slots__ = ("robot_id", "target_node_ids", "priority", "mission_id")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    TARGET_NODE_IDS_FIELD_NUMBER: _ClassVar[int]
    PRIORITY_FIELD_NUMBER: _ClassVar[int]
    MISSION_ID_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    target_node_ids: _containers.RepeatedScalarFieldContainer[str]
    priority: int
    mission_id: str
    def __init__(self, robot_id: _Optional[str] = ..., target_node_ids: _Optional[_Iterable[str]] = ..., priority: _Optional[int] = ..., mission_id: _Optional[str] = ...) -> None: ...

class RouteResponse(_message.Message):
    __slots__ = ("accepted", "error_message", "mission_id")
    ACCEPTED_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    MISSION_ID_FIELD_NUMBER: _ClassVar[int]
    accepted: bool
    error_message: str
    mission_id: str
    def __init__(self, accepted: _Optional[bool] = ..., error_message: _Optional[str] = ..., mission_id: _Optional[str] = ...) -> None: ...

class TelemetryData(_message.Message):
    __slots__ = ("robot_id", "x", "y", "theta", "battery_level", "cv_status", "wifi_signal_dbm", "timestamp_ms", "active_mission_ids")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    THETA_FIELD_NUMBER: _ClassVar[int]
    BATTERY_LEVEL_FIELD_NUMBER: _ClassVar[int]
    CV_STATUS_FIELD_NUMBER: _ClassVar[int]
    WIFI_SIGNAL_DBM_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    ACTIVE_MISSION_IDS_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    x: float
    y: float
    theta: float
    battery_level: float
    cv_status: CVServiceStatus
    wifi_signal_dbm: int
    timestamp_ms: int
    active_mission_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, robot_id: _Optional[str] = ..., x: _Optional[float] = ..., y: _Optional[float] = ..., theta: _Optional[float] = ..., battery_level: _Optional[float] = ..., cv_status: _Optional[_Union[CVServiceStatus, str]] = ..., wifi_signal_dbm: _Optional[int] = ..., timestamp_ms: _Optional[int] = ..., active_mission_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class StartMission(_message.Message):
    __slots__ = ("mission_id", "target_node_ids")
    MISSION_ID_FIELD_NUMBER: _ClassVar[int]
    TARGET_NODE_IDS_FIELD_NUMBER: _ClassVar[int]
    mission_id: str
    target_node_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, mission_id: _Optional[str] = ..., target_node_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class ReturnToBaseCommand(_message.Message):
    __slots__ = ("base_node_id", "mission_id")
    BASE_NODE_ID_FIELD_NUMBER: _ClassVar[int]
    MISSION_ID_FIELD_NUMBER: _ClassVar[int]
    base_node_id: str
    mission_id: str
    def __init__(self, base_node_id: _Optional[str] = ..., mission_id: _Optional[str] = ...) -> None: ...

class ControlCommand(_message.Message):
    __slots__ = ("command", "message", "timestamp_ms", "start_mission", "return_to_base")
    COMMAND_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    START_MISSION_FIELD_NUMBER: _ClassVar[int]
    RETURN_TO_BASE_FIELD_NUMBER: _ClassVar[int]
    command: CommandType
    message: str
    timestamp_ms: int
    start_mission: StartMission
    return_to_base: ReturnToBaseCommand
    def __init__(self, command: _Optional[_Union[CommandType, str]] = ..., message: _Optional[str] = ..., timestamp_ms: _Optional[int] = ..., start_mission: _Optional[_Union[StartMission, _Mapping]] = ..., return_to_base: _Optional[_Union[ReturnToBaseCommand, _Mapping]] = ...) -> None: ...

class BoundingBox(_message.Message):
    __slots__ = ("x_min", "y_min", "x_max", "y_max")
    X_MIN_FIELD_NUMBER: _ClassVar[int]
    Y_MIN_FIELD_NUMBER: _ClassVar[int]
    X_MAX_FIELD_NUMBER: _ClassVar[int]
    Y_MAX_FIELD_NUMBER: _ClassVar[int]
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    def __init__(self, x_min: _Optional[float] = ..., y_min: _Optional[float] = ..., x_max: _Optional[float] = ..., y_max: _Optional[float] = ...) -> None: ...

class DiagnosisRecord(_message.Message):
    __slots__ = ("plant_id", "timestamp_ms", "disease_class", "confidence", "image_path", "detections", "image_jpeg")
    PLANT_ID_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    DISEASE_CLASS_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    IMAGE_PATH_FIELD_NUMBER: _ClassVar[int]
    DETECTIONS_FIELD_NUMBER: _ClassVar[int]
    IMAGE_JPEG_FIELD_NUMBER: _ClassVar[int]
    plant_id: str
    timestamp_ms: int
    disease_class: str
    confidence: float
    image_path: str
    detections: _containers.RepeatedCompositeFieldContainer[BoundingBox]
    image_jpeg: bytes
    def __init__(self, plant_id: _Optional[str] = ..., timestamp_ms: _Optional[int] = ..., disease_class: _Optional[str] = ..., confidence: _Optional[float] = ..., image_path: _Optional[str] = ..., detections: _Optional[_Iterable[_Union[BoundingBox, _Mapping]]] = ..., image_jpeg: _Optional[bytes] = ...) -> None: ...

class SyncDiagnosesRequest(_message.Message):
    __slots__ = ("robot_id", "records")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    RECORDS_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    records: _containers.RepeatedCompositeFieldContainer[DiagnosisRecord]
    def __init__(self, robot_id: _Optional[str] = ..., records: _Optional[_Iterable[_Union[DiagnosisRecord, _Mapping]]] = ...) -> None: ...

class SyncDiagnosesResponse(_message.Message):
    __slots__ = ("success", "synced_count", "error_message")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    SYNCED_COUNT_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    success: bool
    synced_count: int
    error_message: str
    def __init__(self, success: _Optional[bool] = ..., synced_count: _Optional[int] = ..., error_message: _Optional[str] = ...) -> None: ...

class StopRequest(_message.Message):
    __slots__ = ("robot_id", "reason")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    reason: str
    def __init__(self, robot_id: _Optional[str] = ..., reason: _Optional[str] = ...) -> None: ...

class StopResponse(_message.Message):
    __slots__ = ("delivered", "error_message")
    DELIVERED_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    delivered: bool
    error_message: str
    def __init__(self, delivered: _Optional[bool] = ..., error_message: _Optional[str] = ...) -> None: ...

class SkippedTarget(_message.Message):
    __slots__ = ("node_id", "reason")
    NODE_ID_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    node_id: str
    reason: str
    def __init__(self, node_id: _Optional[str] = ..., reason: _Optional[str] = ...) -> None: ...

class MissionResultRequest(_message.Message):
    __slots__ = ("robot_id", "mission_id", "outcome", "scanned_node_ids", "skipped", "returned_to_start")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    MISSION_ID_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    SCANNED_NODE_IDS_FIELD_NUMBER: _ClassVar[int]
    SKIPPED_FIELD_NUMBER: _ClassVar[int]
    RETURNED_TO_START_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    mission_id: str
    outcome: MissionOutcome
    scanned_node_ids: _containers.RepeatedScalarFieldContainer[str]
    skipped: _containers.RepeatedCompositeFieldContainer[SkippedTarget]
    returned_to_start: bool
    def __init__(self, robot_id: _Optional[str] = ..., mission_id: _Optional[str] = ..., outcome: _Optional[_Union[MissionOutcome, str]] = ..., scanned_node_ids: _Optional[_Iterable[str]] = ..., skipped: _Optional[_Iterable[_Union[SkippedTarget, _Mapping]]] = ..., returned_to_start: _Optional[bool] = ...) -> None: ...

class MissionResultResponse(_message.Message):
    __slots__ = ("accepted", "error_message")
    ACCEPTED_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    accepted: bool
    error_message: str
    def __init__(self, accepted: _Optional[bool] = ..., error_message: _Optional[str] = ...) -> None: ...

class RobotEvent(_message.Message):
    __slots__ = ("robot_id", "level", "message", "timestamp_ms")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    LEVEL_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    level: str
    message: str
    timestamp_ms: int
    def __init__(self, robot_id: _Optional[str] = ..., level: _Optional[str] = ..., message: _Optional[str] = ..., timestamp_ms: _Optional[int] = ...) -> None: ...

class RobotEventResponse(_message.Message):
    __slots__ = ("accepted",)
    ACCEPTED_FIELD_NUMBER: _ClassVar[int]
    accepted: bool
    def __init__(self, accepted: _Optional[bool] = ...) -> None: ...

class ReturnToBaseRequest(_message.Message):
    __slots__ = ("robot_id",)
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    def __init__(self, robot_id: _Optional[str] = ...) -> None: ...

class ReturnToBaseResponse(_message.Message):
    __slots__ = ("accepted", "delivered", "base_node_id", "error_message")
    ACCEPTED_FIELD_NUMBER: _ClassVar[int]
    DELIVERED_FIELD_NUMBER: _ClassVar[int]
    BASE_NODE_ID_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    accepted: bool
    delivered: bool
    base_node_id: str
    error_message: str
    def __init__(self, accepted: _Optional[bool] = ..., delivered: _Optional[bool] = ..., base_node_id: _Optional[str] = ..., error_message: _Optional[str] = ...) -> None: ...

class AisleRequest(_message.Message):
    __slots__ = ("robot_id", "aisle_ids")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    AISLE_IDS_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    aisle_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, robot_id: _Optional[str] = ..., aisle_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class AisleResponse(_message.Message):
    __slots__ = ("granted", "blocked_aisle_id", "holder_robot_id")
    GRANTED_FIELD_NUMBER: _ClassVar[int]
    BLOCKED_AISLE_ID_FIELD_NUMBER: _ClassVar[int]
    HOLDER_ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    granted: bool
    blocked_aisle_id: str
    holder_robot_id: str
    def __init__(self, granted: _Optional[bool] = ..., blocked_aisle_id: _Optional[str] = ..., holder_robot_id: _Optional[str] = ...) -> None: ...

class FleetPosesRequest(_message.Message):
    __slots__ = ("robot_id",)
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    def __init__(self, robot_id: _Optional[str] = ...) -> None: ...

class RobotPose(_message.Message):
    __slots__ = ("robot_id", "x", "y", "theta", "timestamp_ms")
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    THETA_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    x: float
    y: float
    theta: float
    timestamp_ms: int
    def __init__(self, robot_id: _Optional[str] = ..., x: _Optional[float] = ..., y: _Optional[float] = ..., theta: _Optional[float] = ..., timestamp_ms: _Optional[int] = ...) -> None: ...

class FleetPosesResponse(_message.Message):
    __slots__ = ("robots",)
    ROBOTS_FIELD_NUMBER: _ClassVar[int]
    robots: _containers.RepeatedCompositeFieldContainer[RobotPose]
    def __init__(self, robots: _Optional[_Iterable[_Union[RobotPose, _Mapping]]] = ...) -> None: ...

class GraphRequest(_message.Message):
    __slots__ = ("robot_id",)
    ROBOT_ID_FIELD_NUMBER: _ClassVar[int]
    robot_id: str
    def __init__(self, robot_id: _Optional[str] = ...) -> None: ...

class GraphResponse(_message.Message):
    __slots__ = ("graph_json",)
    GRAPH_JSON_FIELD_NUMBER: _ClassVar[int]
    graph_json: str
    def __init__(self, graph_json: _Optional[str] = ...) -> None: ...
