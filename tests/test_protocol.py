import threading
import time
from concurrent import futures

import grpc
import pytest

from greenhouse.dispatcher_client import OperatorClient, RobotClient
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2, greenhouse_pb2_grpc


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def dispatcher(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    db.robots.upsert_robot_config('R1', 'robot_1_base', 1)
    servicer = GreenhouseDispatcherServicer(graph_repo=GraphRepository(), db_repo=db)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    yield servicer, db, f'127.0.0.1:{port}'
    server.stop(0)


def _start_agent(addr, events, shutdown):
    client = RobotClient(server_addr=addr)
    client.start_telemetry_loop(
        robot_id='R1',
        get_pose=lambda: (0.0, 0.0, 0.0),
        get_cv_status=lambda: 1,
        on_start_mission=lambda m, t: events.append(('start', m, t)),
        on_stop=lambda: events.append(('stop',)),
        on_return_to_base=lambda b, m: events.append(('rtb', b)),
        on_link_lost=lambda: None,
        shutdown_event=shutdown,
    )


def test_return_to_base_is_pushed_immediately_with_typed_payload(dispatcher):
    servicer, db, addr = dispatcher
    events, shutdown = [], threading.Event()
    _start_agent(addr, events, shutdown)
    try:
        assert _wait_for(lambda: servicer._bus.is_connected('R1'))
        t0 = time.monotonic()
        accepted, delivered, text = OperatorClient(server_addr=addr).return_to_base('R1')
        assert accepted and delivered and 'robot_1_base' in text
        assert _wait_for(lambda: ('rtb', 'robot_1_base') in events, timeout=1.0)
        assert time.monotonic() - t0 < 0.5
        assert db.missions.list_latest_missions()['R1']['status'] == 'RETURNING_TO_BASE'
    finally:
        shutdown.set()


def test_return_to_base_for_offline_robot_waits_for_connection(dispatcher):
    servicer, db, addr = dispatcher
    accepted, delivered, text = OperatorClient(server_addr=addr).return_to_base('R1')
    assert accepted and not delivered and "Roboplatform offline" in text
    assert db.missions.list_latest_missions()['R1']['status'] == 'RTB_REQUESTED'

    events, shutdown = [], threading.Event()
    _start_agent(addr, events, shutdown)
    try:
        assert _wait_for(lambda: ('rtb', 'robot_1_base') in events)
    finally:
        shutdown.set()


def test_assigned_mission_arrives_as_typed_start(dispatcher):
    servicer, db, addr = dispatcher
    events, shutdown = [], threading.Event()
    _start_agent(addr, events, shutdown)
    try:
        assert OperatorClient(server_addr=addr).assign_route('R1', ['plant_1_0', 'plant_1_1'])
        assert _wait_for(lambda: any(e[0] == 'start' for e in events))
    finally:
        shutdown.set()
    start = next(e for e in events if e[0] == 'start')
    assert start[2] == ['plant_1_0', 'plant_1_1']


@pytest.mark.parametrize('prefix', ['RTB:', 'STOP:', 'DONE:'])
def test_assign_route_no_longer_accepts_command_prefixes(dispatcher, prefix):
    _, db, addr = dispatcher
    channel = grpc.insecure_channel(addr)
    stub = greenhouse_pb2_grpc.GreenhouseDispatcherStub(channel)
    resp = stub.AssignRoute(greenhouse_pb2.RouteRequest(robot_id='R1', mission_id=f'{prefix}R1'))
    channel.close()
    assert not resp.accepted
    assert 'R1' not in db.missions.list_latest_missions()
