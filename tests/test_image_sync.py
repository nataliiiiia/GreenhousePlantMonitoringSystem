from concurrent import futures
from dataclasses import replace
from pathlib import Path

import grpc
import pytest

import greenhouse.dispatcher_client.robot as client_mod
from greenhouse.config import CONFIG
from greenhouse.dashboard.process_manager import AgentProcessManager
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.dispatcher_client import RobotClient
from greenhouse.domain.models import DiagnosisRecord
from greenhouse.storage import GraphRepository, RobotBufferRepository, ServerDatabase
from proto import greenhouse_pb2_grpc

JPEG = b'\xff\xd8\xff\xe0' + b'photo' * 200


class CountingServicer(GreenhouseDispatcherServicer):
    calls = 0

    def SyncDiagnoses(self, request, context):
        CountingServicer.calls += 1
        return super().SyncDiagnoses(request, context)


@pytest.fixture
def setup(tmp_path):
    server_dir, robot_dir = tmp_path / 'server', tmp_path / 'robot'
    db = ServerDatabase(server_dir / 'greenhouse.db')
    server_dir.mkdir()
    db.init_schema()
    CountingServicer.calls = 0
    servicer = CountingServicer(
        graph_repo=GraphRepository(server_dir / 'g.json'), db_repo=db, captures_dir=server_dir / 'captures'
    )
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()

    (robot_dir / 'captures').mkdir(parents=True)
    buffer = RobotBufferRepository('Robot1', db_path=robot_dir / 'Robot1_buffer.db')
    buffer.init_schema()
    client = RobotClient(f'127.0.0.1:{port}', agent_captures_dir=robot_dir / 'captures')
    yield db, buffer, client, server_dir, robot_dir
    client.close()
    server.stop(0)


def _add(buffer, robot_dir, plant, ts, data=JPEG):
    img = robot_dir / 'captures' / f'Robot1_{plant}_{ts}.jpg'
    img.write_bytes(data)
    buffer.add(DiagnosisRecord('Robot1', plant, ts, 'Late Blight', 0.9, str(img)))
    return img


def test_photo_reaches_server_and_robot_copy_is_removed(setup):
    db, buffer, client, server_dir, robot_dir = setup
    local = _add(buffer, robot_dir, 'plant_1_0', 1000)

    assert client.sync_buffer('Robot1', buffer) == 1

    [rec] = db.diagnoses.list_diagnoses()
    stored = Path(rec.image_path)
    assert stored.name == 'Robot1_plant_1_0_1000.jpg'
    assert stored.resolve().parent == (server_dir / 'captures').resolve()
    assert stored.read_bytes() == JPEG
    assert buffer.fetch_all() == []
    assert not local.exists()


def test_not_a_jpeg_is_dropped_but_diagnosis_kept(setup):
    db, buffer, client, server_dir, robot_dir = setup
    _add(buffer, robot_dir, 'plant_1_0', 1000, data=b'<script>')

    client.sync_buffer('Robot1', buffer)

    [rec] = db.diagnoses.list_diagnoses()
    assert rec.image_path == ''
    assert not (server_dir / 'captures').exists() or not any((server_dir / 'captures').iterdir())


def test_photos_are_sent_in_batches_under_message_limit(setup, monkeypatch):
    db, buffer, client, _, robot_dir = setup
    grpc_cfg = replace(CONFIG.grpc, sync_batch_bytes=len(JPEG) * 2)
    monkeypatch.setattr(client_mod, 'CONFIG', replace(CONFIG, grpc=grpc_cfg))
    for i in range(5):
        _add(buffer, robot_dir, f'plant_1_{i}', 1000 + i)

    assert client.sync_buffer('Robot1', buffer) == 5

    assert CountingServicer.calls == 3  # 2 + 2 + 1
    assert len(db.diagnoses.list_diagnoses()) == 5


def test_server_offline_keeps_buffer_and_photo(setup):
    db, buffer, _, _, robot_dir = setup
    local = _add(buffer, robot_dir, 'plant_1_0', 1000)
    offline = RobotClient('127.0.0.1:1', timeout_sec=0.5, agent_captures_dir=robot_dir / 'captures')

    assert offline.sync_buffer('Robot1', buffer) == 0

    assert len(buffer.fetch_all()) == 1 and local.exists()
    offline.close()


def test_robot_cannot_send_files_outside_its_captures(setup, tmp_path):
    db, buffer, client, _, _ = setup
    secret = tmp_path / 'secret.jpg'
    secret.write_bytes(JPEG)
    buffer.add(DiagnosisRecord('Robot1', 'plant_1_0', 1000, 'Late Blight', 0.9, str(secret)))

    client.sync_buffer('Robot1', buffer)

    [rec] = db.diagnoses.list_diagnoses()
    assert rec.image_path == ''
    assert secret.exists()


def test_dashboard_does_not_start_agents_when_robots_run_on_board():
    mgr = AgentProcessManager(enabled=False)
    assert mgr.start_daemon('Robot1') is False
    assert mgr.running_robots() == []
