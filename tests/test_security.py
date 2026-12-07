import time
from concurrent import futures

import grpc
import pytest

from greenhouse.config import CONFIG
from greenhouse.dashboard.auth import check_password
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.domain.graph_ops import add_node
from greenhouse.domain.models import GraphNode, GreenhouseGraph
from greenhouse.security import is_valid_id, safe_image_path
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2, greenhouse_pb2_grpc


@pytest.mark.parametrize('value', ['Robot1', 'robot_1-a', 'plant_2_0'])
def test_valid_ids(value):
    assert is_valid_id(value)


@pytest.mark.parametrize('value', ['', '../etc', 'a/b', 'Robot 1', 'робот', 'x' * 65, 'a;rm -rf'])
def test_invalid_ids(value):
    assert not is_valid_id(value)


def test_buffer_path_rejects_traversal():
    with pytest.raises(ValueError):
        CONFIG.paths.buffer_db_path('../../evil')


def test_safe_image_path(tmp_path):
    captures = tmp_path / 'captures'
    captures.mkdir()
    good = captures / 'R1_plant_1_0_1.jpg'
    good.write_bytes(b'x')
    assert safe_image_path(str(good), captures) == good.resolve()
    assert safe_image_path('/etc/passwd', captures) is None
    assert safe_image_path(str(captures / '..' / 'secret.jpg'), captures) is None
    assert safe_image_path(str(captures / 'notes.txt'), captures) is None
    assert safe_image_path('', captures) is None


def test_dispatcher_binds_localhost_by_default(monkeypatch):
    monkeypatch.delenv('GREENHOUSE_GRPC_HOST', raising=False)
    import importlib

    import greenhouse.config as config_mod

    fresh = importlib.reload(config_mod)
    try:
        assert fresh.GrpcConfig().host == '127.0.0.1'
    finally:
        importlib.reload(config_mod)


def test_graph_rejects_unsafe_node_id():
    graph = GreenhouseGraph()
    with pytest.raises(ValueError):
        add_node(graph, GraphNode(node_id='../x', x=0, y=0))


def test_check_password():
    assert check_password('secret', 'secret')
    assert not check_password('wrong', 'secret')
    assert not check_password('', '')


@pytest.fixture
def dispatcher(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    servicer = GreenhouseDispatcherServicer(graph_repo=GraphRepository(tmp_path / 'g.json'), db_repo=db)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    channel = grpc.insecure_channel(f'127.0.0.1:{port}')
    yield db, greenhouse_pb2_grpc.GreenhouseDispatcherStub(channel)
    channel.close()
    server.stop(0)


@pytest.mark.parametrize(
    'call',
    [
        lambda s: s.AssignRoute(greenhouse_pb2.RouteRequest(robot_id='../x', mission_id='m')),
        lambda s: s.StopRobot(greenhouse_pb2.StopRequest(robot_id='')),
        lambda s: s.SyncDiagnoses(greenhouse_pb2.SyncDiagnosesRequest(robot_id='a/b')),
        lambda s: s.ReportEvent(greenhouse_pb2.RobotEvent(robot_id='x y', message='hi')),
        lambda s: list(s.StreamTelemetry(iter([greenhouse_pb2.TelemetryData(robot_id='../x')]))),
    ],
)
def test_invalid_robot_id_is_rejected(dispatcher, call):
    _, stub = dispatcher
    with pytest.raises(grpc.RpcError) as exc:
        call(stub)
    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


def test_sync_diagnoses_drops_unsafe_image_path_and_bad_records(dispatcher):
    db, stub = dispatcher
    now = int(time.time() * 1000)
    resp = stub.SyncDiagnoses(
        greenhouse_pb2.SyncDiagnosesRequest(
            robot_id='R1',
            records=[
                greenhouse_pb2.DiagnosisRecord(
                    plant_id='plant_1_0', timestamp_ms=now, disease_class='Healthy',
                    confidence=0.9, image_path='/etc/passwd',
                ),
                greenhouse_pb2.DiagnosisRecord(
                    plant_id='../evil', timestamp_ms=now, disease_class='Healthy', confidence=0.9,
                ),
                greenhouse_pb2.DiagnosisRecord(
                    plant_id='plant_1_1', timestamp_ms=now, disease_class='Rust', confidence=7.0,
                ),
            ],
        )
    )
    assert resp.success
    records = db.diagnoses.list_diagnoses()
    assert [(r.plant_id, r.image_path) for r in records] == [('plant_1_0', '')]
