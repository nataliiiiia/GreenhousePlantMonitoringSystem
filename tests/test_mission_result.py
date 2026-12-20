import sqlite3
import threading
from concurrent import futures

import grpc
import pytest

from greenhouse.dispatcher_client import RobotClient
from greenhouse.agent.daemon import AgentDaemon
from greenhouse.agent.runner import MissionRunner
from greenhouse.config import CONFIG
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.domain.models import DiagnosisRecord, MissionResult
from greenhouse.storage import GraphRepository, ServerDatabase

GRAPH_REPO = GraphRepository(CONFIG.paths.graph_path)
GRAPH = GRAPH_REPO.load()
ROW_1 = ['plant_1_0', 'plant_1_1', 'plant_1_2']


class FakeDriver:
    def __init__(self, x, y):
        self.x, self.y = x, y

    def get_pose(self):
        return self.x, self.y, 0.0

    def read_proximity(self):
        return False, 0.0

    def capture_rgb_frame(self):
        return object()

    def set_velocity(self, left, right):
        pass

    def stop_wheels(self):
        pass

    def reset_pose(self, x, y, theta):
        self.x, self.y = x, y

    def battery_level(self):
        return 100.0


class FakeNavigator:

    def __init__(self, driver, blocked=(), on_move=None, failure=None):
        self.driver = driver
        self.blocked = {(round(x, 3), round(y, 3)) for x, y in blocked}
        self.on_move = on_move
        self.failure = failure
        self.last_failure = None
        self.last_obstacle_attempts = 0
        self.visited = []
        self.failed_tries = 0

    def move_to_point(self, x, y):
        if self.on_move:
            self.on_move()
        if (round(x, 3), round(y, 3)) in self.blocked:
            self.failed_tries += 1
            self.last_failure = self.failure
            self.last_obstacle_attempts = 3 if self.failure == 'obstacle' else 0
            return False
        self.visited.append((round(x, 3), round(y, 3)))
        self.driver.x, self.driver.y = x, y
        return True

    def turn_left_side_to(self, x, y):
        pass


class FakeVision:
    def __init__(self, fail_on=()):
        self.fail_on = set(fail_on)

    def analyze(self, robot_id, plant_id, frame):
        if plant_id in self.fail_on:
            raise RuntimeError('камера не відповідає')
        return DiagnosisRecord(robot_id, plant_id, 1, 'Healthy', 0.9)


class FakeBuffer:
    def __init__(self):
        self.records = []

    def add(self, record):
        self.records.append(record)


class FakeClient:
    def __init__(self):
        self.events = []

    def assign_route(self, *a, **k):
        return True

    def report_event(self, robot_id, message, level='WARN'):
        self.events.append((level, message))
        return True

    def report_mission_result(self, robot_id, mission_id, result):
        self.results = getattr(self, 'results', []) + [(mission_id, result)]
        return True

    def sync_buffer(self, *a, **k):
        return 0

    def reserve_aisles(self, robot_id, aisle_ids):
        self.reservations = getattr(self, 'reservations', []) + [list(aisle_ids)]
        return True, '', ''

    def get_fleet_poses(self, robot_id):
        return []


def _runner(blocked=(), fail_on=(), on_move=None, start='Base', failure=None, client=None):
    node = GRAPH.nodes[start]
    driver = FakeDriver(node.x, node.y)
    client = client or FakeClient()
    buffer = FakeBuffer()
    runner = MissionRunner.create(
        robot_id='R1',
        driver=driver,
        navigator=FakeNavigator(driver, blocked, on_move, failure),
        classifier=FakeVision(fail_on),
        graph_repo=GRAPH_REPO,
        buffer_repo=buffer,
        link=client,
    )
    runner.client, runner.buffer = client, buffer
    return runner


def _daemon(runner):
    return AgentDaemon('R1', runner, runner._driver, runner.client)


def _xy(node_id):
    n = GRAPH.nodes[node_id]
    return (n.x, n.y)


def test_all_targets_scanned_is_completed():
    result = _runner().run(ROW_1, stop_event=threading.Event())
    assert result.scanned == ROW_1
    assert result.skipped == {}
    assert result.returned_to_start
    assert result.status == 'COMPLETED'


def test_stuck_robot_skips_target_and_continues():
    result = _runner(blocked=[_xy('plant_1_1')]).run(ROW_1, stop_event=threading.Event())
    assert result.skipped == {'plant_1_1': 'не вдалось доїхати до plant_1_1'}
    assert result.scanned == ['plant_1_0', 'plant_1_2']
    assert result.status == 'PARTIAL'


def test_obstacle_skips_point_reports_event_and_goes_on():
    runner = _runner(blocked=[_xy('plant_1_1')], failure='obstacle')
    result = runner.run(ROW_1, stop_event=threading.Event())

    reason = result.skipped['plant_1_1']
    assert 'перешкода на шляху до plant_1_1' in reason and '3 спроб' in reason    
    assert result.scanned == ['plant_1_0', 'plant_1_2']
    assert runner._navigator.failed_tries == 1
    level, message = runner.client.events[0]
    assert level == 'WARN' and 'plant_1_1' in message and 'пропущено' in message


def test_scan_error_is_reported_not_swallowed():
    result = _runner(fail_on={'plant_1_0'}).run(ROW_1, stop_event=threading.Event())
    assert 'помилка сканування' in result.skipped['plant_1_0']
    assert result.scanned == ['plant_1_1', 'plant_1_2']
    assert result.status == 'PARTIAL'


def test_failed_return_makes_mission_partial():
    result = _runner(blocked=[_xy('Base')]).run(['plant_1_0'], stop_event=threading.Event())
    assert result.scanned == ['plant_1_0']
    assert not result.returned_to_start
    assert result.status == 'PARTIAL'


def test_stop_marks_result_stopped():
    stop = threading.Event()
    moves = {'n': 0}

    def on_move():
        moves['n'] += 1
        if moves['n'] == 2:
            stop.set()

    result = _runner(on_move=on_move).run(ROW_1, stop_event=stop)
    assert result.stopped
    assert result.status == 'STOPPED'


def test_crash_mid_mission_keeps_daemon_alive_and_reports_partial_result():
    from proto import greenhouse_pb2

    runner = _runner()
    driver = runner._driver
    real_get_pose = driver.get_pose
    calls = {'n': 0}

    def get_pose_dies_after_first_scan():
        if runner.buffer.records:
            raise ConnectionError('CoppeliaSim off')
        calls['n'] += 1
        return real_get_pose()

    driver.get_pose = get_pose_dies_after_first_scan
    cv_status = [greenhouse_pb2.CV_STATUS_IDLE]

    result = _daemon(runner).handle_command('m1', ROW_1, threading.Event(), cv_status)

    assert result.scanned == ['plant_1_0']
    assert result.skipped == {
        'plant_1_1': 'помилка агента: ConnectionError: CoppeliaSim off',
        'plant_1_2': 'помилка агента: ConnectionError: CoppeliaSim off',
    }
    assert result.status == 'PARTIAL'
    assert runner.client.results == [('m1', result)]
    level, message = runner.client.events[-1]
    assert level == 'ERROR' and 'Обхід аварійно перервано' in message
    assert cv_status[0] == greenhouse_pb2.CV_STATUS_ERROR

    driver.get_pose = real_get_pose
    runner.buffer.records.clear()
    second = _daemon(runner).handle_command('m2', ['plant_1_0'], threading.Event(), cv_status)
    assert second.status == 'COMPLETED'
    assert cv_status[0] == greenhouse_pb2.CV_STATUS_IDLE


def test_crash_during_return_to_base_is_reported_not_raised():
    from proto import greenhouse_pb2

    runner = _runner()

    class BrokenGraphRepo:
        def load(self):
            raise ValueError('greenhouse_graph.json пошкоджено')

    runner._graph_repo = BrokenGraphRepo()
    assert _daemon(runner).handle_command('RTB', ['Base'], threading.Event(), [greenhouse_pb2.CV_STATUS_IDLE]) is None
    level, message = runner.client.events[-1]
    assert level == 'ERROR' and 'пошкоджено' in message


def test_crash_on_graph_load_marks_all_targets_failed():
    from proto import greenhouse_pb2

    runner = _runner()

    class BrokenGraphRepo:
        def load(self):
            raise ValueError('greenhouse_graph.json пошкоджено')

    runner._graph_repo = BrokenGraphRepo()
    result = _daemon(runner).handle_command('m3', ROW_1, threading.Event(), [greenhouse_pb2.CV_STATUS_IDLE])
    assert result.status == 'FAILED'
    assert set(result.skipped) == set(ROW_1)


@pytest.fixture
def dispatcher(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    servicer = GreenhouseDispatcherServicer(graph_repo=GraphRepository(tmp_path / 'g.json'), db_repo=db)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
    from proto import greenhouse_pb2_grpc

    greenhouse_pb2_grpc.add_GreenhouseDispatcherServicer_to_server(servicer, server)
    port = server.add_insecure_port('127.0.0.1:0')
    server.start()
    yield db, RobotClient(server_addr=f'127.0.0.1:{port}')
    server.stop(0)


def test_dispatcher_stores_partial_result_and_logs_skipped(dispatcher):
    db, client = dispatcher
    db.missions.save_mission('m1', 'R1', ROW_1, 1, 1)
    result = MissionResult(scanned=['plant_1_0'], skipped={'plant_1_1': 'не вдалося доїхати до plant_1_1'})
    result.returned_to_start = True

    assert client.report_mission_result('R1', 'm1', result)

    mission = db.missions.list_latest_missions()['R1']
    assert mission['status'] == 'PARTIAL'
    assert mission['result']['skipped'] == {'plant_1_1': 'не вдалося доїхати до plant_1_1'}
    log = db.logs.list_logs(limit=1)[0]
    assert log['level'] == 'WARN' and 'plant_1_1' in log['message']


def test_dispatcher_rejects_result_for_another_robots_mission(dispatcher):
    db, client = dispatcher
    db.missions.save_mission('m1', 'R1', ROW_1, 1, 1)
    result = MissionResult(scanned=ROW_1, returned_to_start=True)
    assert not client.report_mission_result('R2', 'm1', result)
    assert db.missions.list_latest_missions()['R1']['status'] == 'ASSIGNED'


def test_old_database_is_migrated(tmp_path):
    path = tmp_path / 'old.db'
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE missions (mission_id TEXT PRIMARY KEY, robot_id TEXT NOT NULL, "
            "target_nodes_json TEXT NOT NULL, priority INTEGER DEFAULT 1, "
            "status TEXT DEFAULT 'ASSIGNED', created_at_ms INTEGER)"
        )
        conn.execute("INSERT INTO missions VALUES ('m0', 'R1', '[]', 1, 'COMPLETED', 1)")
    db = ServerDatabase(path)
    db.init_schema()
    assert db.missions.list_latest_missions()['R1']['result'] is None


def test_row_with_plants_on_the_right_is_driven_backwards():
    row_2 = ['plant_2_0', 'plant_2_1', 'plant_2_2']
    result = _runner().run(row_2, stop_event=threading.Event())
    assert result.scanned == row_2[::-1]
    assert result.status == 'COMPLETED'
