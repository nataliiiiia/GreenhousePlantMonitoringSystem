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


def _start_server(servicer):
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    return server, f'127.0.0.1:{port}'


@pytest.fixture
def dispatcher(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    servicer = GreenhouseDispatcherServicer(
        graph_repo=GraphRepository(tmp_path / 'graph.json'), db_repo=db
    )
    server, addr = _start_server(servicer)
    yield servicer, addr
    server.stop(0)


def _start_agent(addr, shutdown, *, get_pose=None, on_start=None, on_stop=None, link_timeout=3.0):
    client = RobotClient(server_addr=addr)
    client.start_telemetry_loop(
        robot_id='R1',
        get_pose=get_pose or (lambda: (0.0, 0.0, 0.0)),
        get_cv_status=lambda: 1,
        on_start_mission=on_start or (lambda m, t: None),
        on_stop=on_stop or (lambda: None),
        on_return_to_base=lambda b, m: None,
        on_link_lost=lambda: None,
        shutdown_event=shutdown,
        link_timeout_sec=link_timeout,
    )
    return client


def test_simulator_errors_do_not_close_command_stream(dispatcher):
    servicer, addr = dispatcher
    calls = {'n': 0}
    stops = []

    def flaky_pose():
        calls['n'] += 1
        if 2 <= calls['n'] <= 6:
            raise RuntimeError('CoppeliaSim не відповідає')
        return (0.0, 0.0, 0.0)

    shutdown = threading.Event()
    _start_agent(addr, shutdown, get_pose=flaky_pose, on_stop=lambda: stops.append(1))
    try:
        assert _wait_for(lambda: servicer._bus.is_connected('R1'))
        assert _wait_for(lambda: calls['n'] >= 4, timeout=8.0)
        assert OperatorClient(server_addr=addr).stop_robot('R1')[0]
        assert _wait_for(lambda: stops, timeout=1.0)
        robot = next(r for r in servicer._db_repo.robots.list_robots() if r.robot_id == 'R1')
        assert robot.cv_status == greenhouse_pb2.CV_STATUS_ERROR
    finally:
        shutdown.set()


def test_malformed_start_is_rejected_and_next_one_runs(dispatcher, caplog):
    servicer, addr = dispatcher
    started = []
    shutdown = threading.Event()
    _start_agent(addr, shutdown, on_start=lambda m, t: started.append((m, t)))
    try:
        assert _wait_for(lambda: servicer._bus.is_connected('R1'))
        start = greenhouse_pb2.COMMAND_START_MISSION
        for cmd in (
            greenhouse_pb2.ControlCommand(command=start),
            greenhouse_pb2.ControlCommand(
                command=start, start_mission=greenhouse_pb2.StartMission(target_node_ids=['plant_1_0'])
            ),
            greenhouse_pb2.ControlCommand(
                command=start,
                start_mission=greenhouse_pb2.StartMission(mission_id='m1', target_node_ids=['../x']),
            ),
            greenhouse_pb2.ControlCommand(command=99),
            greenhouse_pb2.ControlCommand(
                command=start,
                start_mission=greenhouse_pb2.StartMission(mission_id='m2', target_node_ids=['plant_1_0']),
            ),
        ):
            servicer._bus.push('R1', cmd)
        assert _wait_for(lambda: started)
        time.sleep(0.2)
    finally:
        shutdown.set()
    assert started == [('m2', ['plant_1_0'])]
    assert 'без даних start_mission' in caplog.text
    assert 'некоректним mission_id' in caplog.text
    assert 'некоректні ID цілей' in caplog.text
    assert 'невідома команда' in caplog.text


class _Fatal(BaseException):
    ...

@pytest.mark.filterwarnings('ignore::pytest.PytestUnhandledThreadExceptionWarning')
def test_dead_worker_thread_is_restarted(dispatcher, caplog):
    servicer, addr = dispatcher
    calls = []

    def on_stop():
        calls.append(1)
        if len(calls) == 1:
            raise _Fatal()

    shutdown = threading.Event()
    _start_agent(addr, shutdown, on_stop=on_stop)
    try:
        assert _wait_for(lambda: servicer._bus.is_connected('R1'))
        OperatorClient(server_addr=addr).stop_robot('R1')
        assert _wait_for(lambda: 'Потік команд перезапущено' in caplog.text, timeout=3.0)
        assert _wait_for(lambda: servicer._bus.is_connected('R1'), timeout=5.0)
        assert _wait_for(
            lambda: OperatorClient(server_addr=addr).stop_robot('R1')[0] and len(calls) >= 2,
            timeout=5.0,
        )
    finally:
        shutdown.set()


class _HangingDispatcher(greenhouse_pb2_grpc.GreenhouseDispatcherServicer):

    def __init__(self):
        self.streams = 0

    def StreamTelemetry(self, request_iterator, context):
        self.streams += 1
        while context.is_active():
            time.sleep(0.1)
        return
        


def test_hung_stream_is_cancelled_and_reconnected():
    servicer = _HangingDispatcher()
    server, addr = _start_server(servicer)
    shutdown = threading.Event()
    _start_agent(addr, shutdown, link_timeout=1.0)
    try:
        assert _wait_for(lambda: servicer.streams >= 2, timeout=8.0)
    finally:
        shutdown.set()
        server.stop(0)
