import math
import queue
import threading
import time
from dataclasses import replace
from unittest import mock

import pytest

import greenhouse.agent.aisle_booking as aisle_mod
import greenhouse.agent.runner as runner_mod
from greenhouse.agent.navigator import RobotNavigator
from greenhouse.config import CONFIG
from greenhouse.dispatcher.aisles import AisleRegistry
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.domain.graph_ops import partition_plants
from greenhouse.domain.models import GraphNode, GreenhouseGraph
from greenhouse.storage import GraphRepository, ServerDatabase
from greenhouse.domain.models import TelemetrySnapshot
from proto import greenhouse_pb2

from test_mission_result import GRAPH, ROW_1, FakeClient, _runner
from test_navigator import _DiffDriveModel

ROW_2 = ['plant_2_0', 'plant_2_1', 'plant_2_2']
BASES = {'Robot1': 'robot_1_base', 'Robot2': 'Base'}


def test_each_robot_gets_whole_aisle_nearest_to_its_base():
    split = partition_plants(GRAPH, GRAPH.plant_ids, BASES)
    assert split == {'Robot1': ROW_1, 'Robot2': ROW_2}


def test_aisle_is_not_split_between_robots():
    split = partition_plants(GRAPH, ['plant_1_0', 'plant_1_2'], BASES)
    assert sorted(map(len, split.values())) == [0, 2]


def test_loads_are_balanced_by_plant_count():
    nodes = {'Base': GraphNode('Base', 0.0, 0.0, 'base')}
    edges = []
    for row, size in enumerate((4, 1, 1)):
        prev = 'Base'
        for i in range(size):
            pid = f'p{row}_{i}'
            nodes[pid] = GraphNode(pid, float(row), float(i + 1), 'plant')
            edges.append((prev, pid))
            prev = pid
    graph = GreenhouseGraph(nodes=nodes, edges=edges)
    split = partition_plants(graph, graph.plant_ids, {'A': 'Base', 'B': 'Base'})
    assert sorted(map(len, split.values())) == [2, 4]


def test_registry_gives_aisle_to_one_robot_at_a_time():
    reg = AisleRegistry()
    assert reg.reserve('R1', ['a1'], now=0) == (True, '', '')
    assert reg.reserve('R2', ['a2', 'a1'], now=0) == (False, 'a1', 'R1')
    assert reg.snapshot() == {'a1': 'R1'}
    assert reg.reserve('R1', ['a2'], now=1)[0]
    assert reg.snapshot() == {'a2': 'R1'}
    assert reg.reserve('R1', [], now=2)[0]
    assert reg.snapshot() == {}


def test_registry_frees_aisles_of_robot_long_offline():
    reg = AisleRegistry(offline_release_sec=60)
    reg.reserve('R1', ['a1'], now=0)
    assert not reg.reserve('R2', ['a1'], now=30)[0]
    assert reg.reserve('R2', ['a1'], now=61)[0]


@pytest.fixture
def servicer(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    return GreenhouseDispatcherServicer(graph_repo=GraphRepository(tmp_path / 'g.json'), db_repo=db), db


def _reserve(svc, robot, aisles):
    return svc.ReserveAisles(greenhouse_pb2.AisleRequest(robot_id=robot, aisle_ids=aisles), mock.Mock())


def test_dispatcher_reserves_and_frees_aisles_of_idle_robot(servicer):
    svc, _ = servicer
    assert _reserve(svc, 'Robot1', ['plant_1_0']).granted
    resp = _reserve(svc, 'Robot2', ['plant_1_0'])
    assert not resp.granted and resp.holder_robot_id == 'Robot1'

    svc._handle_telemetry(greenhouse_pb2.TelemetryData(robot_id='Robot1', active_mission_ids=['m1']), queue.Queue())
    assert not _reserve(svc, 'Robot2', ['plant_1_0']).granted
    svc._handle_telemetry(greenhouse_pb2.TelemetryData(robot_id='Robot1'), queue.Queue())
    assert _reserve(svc, 'Robot2', ['plant_1_0']).granted


def test_fleet_poses_skip_self_and_stale_robots(servicer):
    svc, db = servicer
    now = int(time.time() * 1000)
    for rid, ts in (('Robot1', now), ('Robot2', now), ('Robot3', now - 60_000)):
        db.robots.upsert_robot_telemetry(TelemetrySnapshot(rid, 1.0, 2.0, 0.0, 90.0, 1, -50, ts))
    resp = svc.GetFleetPoses(greenhouse_pb2.FleetPosesRequest(robot_id='Robot1'), mock.Mock())
    assert [r.robot_id for r in resp.robots] == ['Robot2']


class BusyAisleClient(FakeClient):

    def __init__(self, busy_for=math.inf):
        super().__init__()
        self.busy_for = busy_for
        self.denied = 0
        self.reservations = []

    def reserve_aisles(self, robot_id, aisle_ids):
        self.reservations.append(list(aisle_ids))
        if 'plant_1_0' in aisle_ids and self.denied < self.busy_for:
            self.denied += 1
            return False, 'plant_1_0', 'Robot2'
        return True, '', ''


@pytest.fixture
def fast_wait(monkeypatch):
    nav = replace(CONFIG.navigation, aisle_wait_timeout_sec=0.2, aisle_poll_sec=0.02)
    fast = replace(CONFIG, navigation=nav)
    monkeypatch.setattr(runner_mod, 'CONFIG', fast)
    monkeypatch.setattr(aisle_mod, 'CONFIG', fast)


def test_robot_does_free_aisle_first_and_comes_back(fast_wait):
    runner = _runner(start='Base', client=BusyAisleClient(busy_for=3))

    result = runner.run(ROW_1 + ROW_2, stop_event=threading.Event())

    assert result.scanned == ROW_2[::-1] + ROW_1
    assert result.skipped == {}
    assert runner.client.reservations[-1] == []


def test_robot_skips_aisle_that_stays_busy_with_clear_reason(fast_wait):
    runner = _runner(start='Base', client=BusyAisleClient())

    result = runner.run(ROW_1, stop_event=threading.Event())

    assert result.scanned == []
    assert set(result.skipped) == set(ROW_1)
    assert all('зайнятий робоплатформою Robot2' in r for r in result.skipped.values())
    assert any('Robot2' in m for _, m in runner.client.events)


def test_robot_reserves_every_aisle_on_its_path():
    runner = _runner(start='Base')
    client = runner.client

    runner.run(['plant_1_2', 'plant_2_2'], stop_event=threading.Event())

    assert ['plant_1_0', 'plant_2_0'] in client.reservations


class _BlockedFor(_DiffDriveModel):
    def __init__(self, *a, blocked_sec, **k):
        super().__init__(*a, **k)
        self.until = time.monotonic() + blocked_sec

    def read_proximity(self):
        return (True, 0.2) if time.monotonic() < self.until else (False, 0.0)


def test_lower_priority_robot_waits_instead_of_bypassing():
    driver = _BlockedFor(0.0, 0.0, 0.0, blocked_sec=0.6)
    x, y, _ = driver.get_pose()
    nav = RobotNavigator(
        'Robot2',
        driver,
        config=replace(CONFIG.navigation, move_timeout_sec=10.0),
        fleet_poses=lambda: [('Robot1', x + 0.4, y)],
    )
    try:
        assert nav.move_to_point(x + 0.5, y)
    finally:
        driver.close()
    assert nav.last_obstacle_attempts == 0
    assert driver.rotated < math.radians(20)


def test_robot_behind_is_not_treated_as_obstacle_ahead():
    driver = _DiffDriveModel(0.0, 0.0, 0.0)
    x, y, _ = driver.get_pose()
    nav = RobotNavigator('Robot2', driver, fleet_poses=lambda: [('Robot1', x - 0.4, y)])
    try:
        assert nav.robot_ahead() is None
    finally:
        driver.close()
