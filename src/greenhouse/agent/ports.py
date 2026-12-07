from __future__ import annotations

from typing import Any, Protocol

from greenhouse.domain.models import DiagnosisRecord, GreenhouseGraph, MissionResult


class GraphSource(Protocol):
    def load(self) -> GreenhouseGraph: ...


class DiagnosisBuffer(Protocol):
    def add(self, record: DiagnosisRecord) -> Any: ...


class PlantClassifier(Protocol):
    def analyze(self, robot_id: str, plant_id: str, frame_rgb: Any) -> DiagnosisRecord: ...


class EventReporter(Protocol):
    def report_event(self, robot_id: str, message: str, level: str = "WARN") -> bool: ...


class AisleBroker(Protocol):
    def reserve_aisles(self, robot_id: str, aisle_ids: list[str]) -> tuple[bool | None, str, str]: ...


class DiagnosisUploader(Protocol):
    def sync_buffer(self, robot_id: str, buffer_repo: Any) -> int: ...


class MissionLink(EventReporter, AisleBroker, DiagnosisUploader, Protocol):
    ...


class CommandLink(EventReporter, Protocol):

    def report_mission_result(self, robot_id: str, mission_id: str, result: MissionResult) -> bool: ...

    def start_telemetry_loop(self, robot_id: str, **callbacks: Any) -> Any:
        ...
