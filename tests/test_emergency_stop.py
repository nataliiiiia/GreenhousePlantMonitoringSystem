import sqlite3
import threading
import time
from concurrent import futures

import grpc
import pytest

from greenhouse.dispatcher_client import OperatorClient, RobotClient
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2, greenhouse_pb2_grpc
from src.greenhouse.agent.sim_driver import CoppeliaSimDriver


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
    servicer = GreenhouseDispatcherServicer(
        graph_repo=GraphRepository(tmp_path / 'graph.json'), db_repo=db
    )
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    yield server, servicer, db, f'127.0.0.1:{port}', tmp_path
    server.stop(0)


@pytest.fixture
def agent(dispatcher):
    _, _, _, addr, _ = dispatcher
    events: dict[str, float] = {}
    shutdown = threading.Event()
    client = RobotClient(server_addr=addr)
    client.start_telemetry_loop(
        robot_id='R1',
        get_pose=lambda: (0.0, 0.0, 0.0),
        get_cv_status=lambda: 1,
        on_start_mission=lambda m, t: events.setdefault('start', time.monotonic()),
        on_stop=lambda: events.setdefault('stop', time.monotonic()),
        on_return_to_base=lambda b, m: None,
        on_link_lost=lambda: events.setdefault('lost', time.monotonic()),
        shutdown_event=shutdown,
        link_timeout_sec=3.0,
    )
    yield events
    shutdown.set()
    client.close()


def test_stop_offline_robot_reports_not_delivered_and_stops_rtb(dispatcher):
    _, _, db, addr, _ = dispatcher
    db.missions.request_return_to_base('R1', 'Base', 1)
    db.missions.consume_return_to_base_request('R1')

    ok, err = OperatorClient(server_addr=addr).stop_robot('R1')

    assert not ok and err
    assert db.missions.list_latest_missions()['R1']['status'] == 'STOPPED'


def test_stop_reaches_connected_robot_immediately(dispatcher, agent):
    _, servicer, _, addr, _ = dispatcher
    assert _wait_for(lambda: servicer._bus.is_connected('R1'))

    t0 = time.monotonic()
    ok, _ = OperatorClient(server_addr=addr).stop_robot('R1')

    assert ok
    assert _wait_for(lambda: 'stop' in agent, timeout=1.0)
    assert agent['stop'] - t0 < 0.3


def test_bad_command_and_bad_db_row_do_not_kill_stream(dispatcher, agent):
    _, servicer, db, addr, tmp = dispatcher
    assert _wait_for(lambda: servicer._bus.is_connected('R1'))

    db.missions.save_mission('bad', 'R1', ['x'], 1, int(time.time() * 1000))
    with sqlite3.connect(tmp / 'greenhouse.db') as conn:
        conn.execute("UPDATE missions SET target_nodes_json = '[1' WHERE mission_id = 'bad'")
    servicer._bus.push(
        'R1',
        greenhouse_pb2.ControlCommand(command=greenhouse_pb2.COMMAND_START_MISSION),
    )
    time.sleep(1.5)

    ok, _ = OperatorClient(server_addr=addr).stop_robot('R1')
    assert ok
    assert _wait_for(lambda: 'stop' in agent, timeout=1.0)


def test_watchdog_fires_when_dispatcher_disappears(dispatcher, agent):
    server, servicer, _, _, _ = dispatcher
    assert _wait_for(lambda: servicer._bus.is_connected('R1'))
    server.stop(0)
    assert _wait_for(lambda: 'lost' in agent, timeout=6.0)


class _FakeSim:
    def __init__(self):
        self.velocities = {}

    def setJointTargetVelocity(self, joint, value):
        self.velocities[joint] = value


def test_halt_blocks_set_velocity_until_resume():
    driver = CoppeliaSimDriver.__new__(CoppeliaSimDriver)
    driver._lock = threading.Lock()
    driver._halted = False
    driver._sim = _FakeSim()
    driver._fl, driver._bl, driver._fr, driver._br = 1, 2, 3, 4

    driver.set_velocity(1.0, 1.0)
    driver.halt()
    driver.set_velocity(1.0, 1.0)
    assert all(v == 0.0 for v in driver._sim.velocities.values())

    driver.resume()
    driver.set_velocity(1.0, 1.0)
    assert driver._sim.velocities[1] == 1.0
