import os
import shutil
import stat
import subprocess
from pathlib import Path
from concurrent import futures

import grpc
import pytest

from greenhouse.auth import (
    AuthInterceptor,
    TokenRegistry,
    create_channel,
    hash_token,
    server_credentials,
)
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.dispatcher_client import OperatorClient, RobotClient
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2, greenhouse_pb2_grpc


def _event(robot_id):
    return greenhouse_pb2.RobotEvent(robot_id=robot_id, level='INFO', message='hi', timestamp_ms=1)


def _start(tmp_path, registry, credentials=None):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    db.robots.upsert_robot_config('R1', 'robot_1_base', 1)
    db.robots.upsert_robot_config('R2', 'robot_2_base', 2)
    servicer = GreenhouseDispatcherServicer(graph_repo=GraphRepository(), db_repo=db, auth=registry)
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=4),
        interceptors=[AuthInterceptor(registry)] if registry else None,
    )
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    if credentials is None:
        port = server.add_insecure_port('127.0.0.1:0')
    else:
        port = server.add_secure_port('127.0.0.1:0', credentials)
    server.start()
    return server, f'127.0.0.1:{port}', db


def _code(stub_call):
    with pytest.raises(grpc.RpcError) as err:
        stub_call()
    return err.value.code()


def test_registry_stores_only_hashes(tmp_path):
    registry = TokenRegistry()
    robot = registry.issue_robot('R1')
    operator = registry.issue_operator()
    path = tmp_path / 'secrets' / 'tokens.json'
    registry.save(path)

    text = path.read_text()
    assert robot not in text and operator not in text
    assert hash_token(robot) in text

    loaded = TokenRegistry.load(path)
    assert loaded.identify(robot).name == 'R1'
    assert loaded.identify(operator).is_operator
    assert loaded.identify('wrong') is None
    assert loaded.identify('') is None

    assert loaded.revoke_robot('R1')
    assert loaded.identify(robot) is None
    with pytest.raises(ValueError):
        loaded.issue_robot('operator')


def test_roles_and_robot_identity(tmp_path):
    registry = TokenRegistry()
    r1 = registry.issue_robot('R1')
    operator = registry.issue_operator()
    server, addr, db = _start(tmp_path, registry)
    try:
        anon = greenhouse_pb2_grpc.GreenhouseDispatcherStub(create_channel(addr))
        robot = greenhouse_pb2_grpc.GreenhouseDispatcherStub(create_channel(addr, r1))
        oper = greenhouse_pb2_grpc.GreenhouseDispatcherStub(create_channel(addr, operator))
        stop = greenhouse_pb2.StopRequest(robot_id='R2', reason='test')

        assert _code(lambda: anon.ReportEvent(_event('R1'))) == grpc.StatusCode.UNAUTHENTICATED
        assert _code(lambda: anon.StopRobot(stop)) == grpc.StatusCode.UNAUTHENTICATED

        assert robot.ReportEvent(_event('R1')).accepted
        assert _code(lambda: robot.ReportEvent(_event('R2'))) == grpc.StatusCode.PERMISSION_DENIED
        assert _code(lambda: robot.StopRobot(stop)) == grpc.StatusCode.PERMISSION_DENIED

        oper.StopRobot(stop)
        assert _code(lambda: oper.ReportEvent(_event('R1'))) == grpc.StatusCode.PERMISSION_DENIED

        assert RobotClient(addr, token=r1).report_event('R1', 'ok', 'INFO')
        assert not RobotClient(addr, token=r1).report_event('R2', 'чужий', 'INFO')
        ok, _ = OperatorClient(addr, token=operator).stop_robot('R1')
        assert not ok  # R1 не на зв'язку, але виклик пройшов автентифікацію
        logs = [row for row in db.logs.list_logs() if 'Оператор зупинив' in str(row) or 'Не вдалося' in str(row)]
        assert logs
    finally:
        server.stop(0)


def test_telemetry_stream_rejects_foreign_robot(tmp_path):
    registry = TokenRegistry()
    r1 = registry.issue_robot('R1')
    server, addr, _ = _start(tmp_path, registry)
    try:
        stub = greenhouse_pb2_grpc.GreenhouseDispatcherStub(create_channel(addr, r1))
        call = stub.StreamTelemetry(iter([greenhouse_pb2.TelemetryData(robot_id='R2')]))
        assert _code(lambda: next(call)) == grpc.StatusCode.PERMISSION_DENIED
    finally:
        server.stop(0)


def test_without_tokens_file_everything_is_open(tmp_path):
    server, addr, _ = _start(tmp_path, None)
    try:
        assert RobotClient(addr).report_event('R1', 'ok', 'INFO')
    finally:
        server.stop(0)


def _openssl() -> str | None:
    found = shutil.which('openssl')
    if found:
        return found
    for root in (os.environ.get('ProgramFiles', ''), os.environ.get('ProgramFiles(x86)', '')):
        candidate = Path(root) / 'Git' / 'usr' / 'bin' / 'openssl.exe'
        if root and candidate.exists():
            return str(candidate)
    return None


@pytest.fixture
def self_signed(tmp_path):
    openssl = _openssl()
    if openssl is None:
        pytest.skip()
    cert, key = tmp_path / 'server.crt', tmp_path / 'server.key'
    subprocess.run(
        [
            openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
            '-subj', '/CN=greenhouse-dispatcher',
            '-addext', 'subjectAltName=DNS:greenhouse-dispatcher,IP:127.0.0.1',
            '-keyout', str(key), '-out', str(cert),
        ],
        check=True,
        capture_output=True,
    )
    return cert, key


def test_tls_with_token(tmp_path, self_signed):
    cert, key = self_signed
    registry = TokenRegistry()
    r1 = registry.issue_robot('R1')
    server, addr, _ = _start(tmp_path, registry, server_credentials(str(cert), str(key)))
    try:
        assert RobotClient(addr, token=r1, tls_ca=str(cert)).report_event('R1', 'tls', 'INFO')
        assert RobotClient(
            addr, token=r1, tls_ca=str(cert), tls_server_name='greenhouse-dispatcher'
        ).report_event('R1', 'tls', 'INFO')
        assert not RobotClient(addr, timeout_sec=1.0, token=r1).report_event('R1', 'plain', 'INFO')
    finally:
        server.stop(0)
        