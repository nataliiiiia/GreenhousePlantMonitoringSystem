from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

def _parse_robots_env() -> tuple[str, ...]:
    raw = os.getenv('GREENHOUSE_ROBOTS', 'Robot1,Robot2')
    robots = tuple(r.strip() for r in raw.split(',') if r.strip())
    return robots or ('Robot1',)


@dataclass(frozen=True)
class FleetConfig:
    default_robots: tuple[str, ...] = field(default_factory=_parse_robots_env)
    manage_local_agents: bool = os.getenv('GREENHOUSE_MANAGE_AGENTS', '1') != '0'


@dataclass(frozen=True)
class PathsConfig:
    data_dir: Path = PROJECT_ROOT / 'data'
    graph_path: Path = field(init=False)
    server_db_path: Path = field(init=False)
    buffers_dir: Path = field(init=False)
    captures_dir: Path = field(init=False)
    agent_captures_dir: Path = field(init=False)
    model_path: Path = Path(os.getenv('GREENHOUSE_MODEL_PATH', str(PROJECT_ROOT / 'best.pt')))

    def __post_init__(self) -> None:
        object.__setattr__(self, 'graph_path', self.data_dir / 'greenhouse_graph.json')
        object.__setattr__(self, 'server_db_path', self.data_dir / 'greenhouse.db')
        object.__setattr__(self, 'buffers_dir', self.data_dir / 'buffers')
        object.__setattr__(self, 'captures_dir', self.data_dir / 'captures')
        object.__setattr__(self, 'agent_captures_dir', self.buffers_dir / 'captures')

    def buffer_db_path(self, robot_id: str) -> Path:
        from greenhouse.security import require_valid_id

        return self.buffers_dir / f'{require_valid_id(robot_id, 'robot_id')}_buffer.db'

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.buffers_dir.mkdir(parents=True, exist_ok=True)
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        self.agent_captures_dir.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class GrpcConfig:
    host: str = os.getenv('GREENHOUSE_GRPC_HOST', '127.0.0.1')
    port: int = int(os.getenv('GREENHOUSE_GRPC_PORT', '50051'))
    client_target: str = os.getenv('GREENHOUSE_SERVER_ADDR', '127.0.0.1:50051')
    max_workers: int = int(os.getenv('GREENHOUSE_GRPC_WORKERS', '10'))
    rpc_timeout_sec: float = float(os.getenv('GREENHOUSE_RPC_TIMEOUT', '3.0'))
    max_image_bytes: int = 2 * 1024 * 1024
    sync_batch_bytes: int = 3 * 1024 * 1024
    max_message_bytes: int = 8 * 1024 * 1024
    tls_cert: str = os.getenv('GREENHOUSE_TLS_CERT', '')
    tls_key: str = os.getenv('GREENHOUSE_TLS_KEY', '')
    tls_ca: str = os.getenv('GREENHOUSE_TLS_CA', '')
    tls_server_name: str = os.getenv('GREENHOUSE_TLS_SERVER_NAME', '')
    tokens_file: str = os.getenv('GREENHOUSE_TOKENS_FILE', '')
    robot_token: str = os.getenv('GREENHOUSE_ROBOT_TOKEN', '')
    operator_token: str = os.getenv('GREENHOUSE_OPERATOR_TOKEN', '')


@dataclass(frozen=True)
class DatabaseConfig:
    sqlite_timeout_sec: float = float(os.getenv('GREENHOUSE_SQLITE_TIMEOUT', '10.0'))
    wal_mode: bool = True


@dataclass(frozen=True)
class NavigationConfig:
    wheel_speed: float = float(os.getenv('GREENHOUSE_WHEEL_SPEED', '0.75'))
    turn_speed: float = float(os.getenv('GREENHOUSE_TURN_SPEED', '0.55'))
    stop_dist_m: float = float(os.getenv('GREENHOUSE_STOP_DIST_M', '0.06'))
    obstacle_dist_m: float = float(os.getenv('GREENHOUSE_OBSTACLE_DIST_M', '0.35'))
    bypass_step_m: float = 0.35
    max_scan_dist_m: float = float(os.getenv('GREENHOUSE_MAX_SCAN_DIST_M', '1.05'))
    yaw_offset: float = 0.0
    turn_cost_m_per_rad: float = float(os.getenv('GREENHOUSE_TURN_COST_M_PER_RAD', '0.5'))
    move_timeout_sec: float = float(os.getenv('GREENHOUSE_MOVE_TIMEOUT_SEC', '30.0'))
    max_obstacle_attempts: int = int(os.getenv('GREENHOUSE_MAX_OBSTACLE_ATTEMPTS', '3'))
    obstacle_progress_reset_m: float = 0.2
    near_dist_m: float = 0.25
    near_max_angle_rad: float = 0.785
    at_base_tolerance_m: float = 0.3
    max_spin_without_progress_rad: float = 2 * 3.141592653589793
    low_battery_threshold: float = 15.0
    link_timeout_sec: float = float(os.getenv('GREENHOUSE_LINK_TIMEOUT', '3.0'))
    link_loss_action: str = os.getenv('GREENHOUSE_LINK_LOSS_ACTION', 'stop')
    aisle_wait_timeout_sec: float = float(os.getenv('GREENHOUSE_AISLE_WAIT_SEC', '120'))
    aisle_poll_sec: float = 1.0
    robot_yield_wait_sec: float = float(os.getenv('GREENHOUSE_ROBOT_YIELD_SEC', '15'))
    robot_detect_radius_m: float = 0.8


@dataclass(frozen=True)
class VisionConfig:
    conf_threshold: float = 0.35
    no_detection_label: str = 'No Detection'


@dataclass(frozen=True)
class AppConfig:
    paths: PathsConfig = field(default_factory=PathsConfig)
    grpc: GrpcConfig = field(default_factory=GrpcConfig)
    db: DatabaseConfig = field(default_factory=DatabaseConfig)
    navigation: NavigationConfig = field(default_factory=NavigationConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    fleet: FleetConfig = field(default_factory=FleetConfig)



CONFIG = AppConfig()
