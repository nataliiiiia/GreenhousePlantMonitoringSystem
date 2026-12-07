import queue
import threading
import time
from unittest import mock

import pytest

from greenhouse.dispatcher.coordinator import MISSION_ACK_GRACE_MS
from greenhouse.dispatcher.servicer import GreenhouseDispatcherServicer
from greenhouse.storage import GraphRepository, ServerDatabase
from proto import greenhouse_pb2

from test_mission_result import _daemon, _runner


@pytest.fixture
def env(tmp_path):
    db = ServerDatabase(tmp_path / 'greenhouse.db')
    db.init_schema()
    servicer = GreenhouseDispatcherServicer(
        graph_repo=GraphRepository(tmp_path / 'graph.json'), db_repo=db
    )
    return servicer, db


def _telemetry(servicer, active=(), robot_id='R1'):
    q: queue.Queue = queue.Queue()
    servicer._handle_telemetry(
        greenhouse_pb2.TelemetryData(
            robot_id=robot_id,
            battery_level=95.0,
            timestamp_ms=int(time.time() * 1000),
            active_mission_ids=list(active),
        ),
        q,
    )
    return q.get_nowait()


def _now():
    return int(time.time() * 1000)


def _status(db, mission_id):
    import sqlite3

    with sqlite3.connect(db.db_path) as conn:
        return conn.execute('SELECT status FROM missions WHERE mission_id = ?', (mission_id,)).fetchone()[0]


def _report(servicer, mission_id, outcome, skipped=(), returned=True):
    return servicer.ReportMissionResult(
        greenhouse_pb2.MissionResultRequest(
            robot_id='R1',
            mission_id=mission_id,
            outcome=outcome,
            skipped=[greenhouse_pb2.SkippedTarget(node_id=n, reason=r) for n, r in skipped],
            returned_to_start=returned,
        ),
        mock.Mock(),
    )


def test_mission_robot_no_longer_runs_becomes_interrupted(env):
    servicer, db = env
    db.missions.save_mission('m1', 'R1', ['plant_1_0'], 1, _now() + 1)
    db.missions.update_mission_status('m1', 'RUNNING')

    _telemetry(servicer, active=[])

    assert _status(db, 'm1') == 'INTERRUPTED'
    assert any('перервано' in log['message'] for log in db.logs.list_logs())


def test_freshly_sent_mission_is_not_interrupted_before_ack(env):
    servicer, db = env
    db.missions.save_mission('m1', 'R1', ['plant_1_0'], 1, _now() + 1)

    cmd = _telemetry(servicer, active=[])
    assert cmd.command == greenhouse_pb2.COMMAND_START_MISSION

    _telemetry(servicer, active=[])
    assert _status(db, 'm1') == 'RUNNING'

    servicer._fleet._pushed_at['m1'] -= MISSION_ACK_GRACE_MS + 1
    _telemetry(servicer, active=[])
    assert _status(db, 'm1') == 'INTERRUPTED'


def test_next_mission_waits_while_robot_busy(env):
    servicer, db = env
    db.missions.save_mission('m1', 'R1', ['plant_1_0'], 1, _now() + 1)
    _telemetry(servicer)
    db.missions.save_mission('m2', 'R1', ['plant_1_1'], 1, _now() + 2)

    cmd = _telemetry(servicer, active=['m1'])

    assert cmd.command == greenhouse_pb2.COMMAND_CONTINUE
    assert _status(db, 'm1') == 'RUNNING'
    assert _status(db, 'm2') == 'ASSIGNED'
    assert db.missions.list_latest_missions()['R1']['mission_id'] == 'm1'

    assert _report(servicer, 'm1', greenhouse_pb2.MISSION_COMPLETED).accepted
    cmd = _telemetry(servicer, active=[])
    assert cmd.command == greenhouse_pb2.COMMAND_START_MISSION
    assert cmd.start_mission.mission_id == 'm2'


@pytest.mark.parametrize(
    'outcome, skipped, expected',
    [
        (greenhouse_pb2.MISSION_COMPLETED, (), 'AT_BASE'),
        (greenhouse_pb2.MISSION_FAILED, (('Base', 'немає шляху'),), 'RTB_FAILED'),
    ],
)
def test_return_to_base_gets_final_status(env, outcome, skipped, expected):
    servicer, db = env
    db.missions.request_return_to_base('R1', 'Base', 1)

    cmd = _telemetry(servicer)
    rtb_id = cmd.return_to_base.mission_id
    assert cmd.command == greenhouse_pb2.COMMAND_RETURN_TO_BASE
    assert rtb_id.startswith('RTB:R1:')
    assert _status(db, rtb_id) == 'RETURNING_TO_BASE'

    assert _report(servicer, rtb_id, outcome, skipped, returned=not skipped).accepted
    assert _status(db, rtb_id) == expected
    _telemetry(servicer, active=[])
    assert _status(db, rtb_id) == expected


def test_stop_does_not_overwrite_finished_result(env):
    servicer, db = env
    db.missions.save_mission('m1', 'R1', ['plant_1_0'], 1, _now() + 1)
    _telemetry(servicer)
    _report(servicer, 'm1', greenhouse_pb2.MISSION_PARTIAL, (('plant_1_0', 'перешкода'),))
    db.missions.save_mission('m2', 'R1', ['plant_1_1'], 1, _now() + 2)

    servicer._fleet.emergency_stop('R1', 'test')

    assert _status(db, 'm1') == 'PARTIAL'
    assert _status(db, 'm2') == 'STOPPED'


def test_agent_reports_return_to_base_result():
    runner = _runner(start='Base')
    assert _daemon(runner).handle_command(
        'RTB:R1:1', ['Base'], threading.Event(), [greenhouse_pb2.CV_STATUS_IDLE]
    ) is None
    mission_id, result = runner.client.results[-1]
    assert mission_id == 'RTB:R1:1'
    assert result.status == 'COMPLETED' and result.returned_to_start


def test_agent_reports_failed_return_to_base():
    runner = _runner(start='Base')
    _daemon(runner).handle_command('RTB:R1:2', ['nowhere'], threading.Event(), [greenhouse_pb2.CV_STATUS_IDLE])
    mission_id, result = runner.client.results[-1]
    assert mission_id == 'RTB:R1:2'
    assert result.status == 'FAILED' and 'nowhere' in result.skipped


def test_mission_waiting_too_long_is_cancelled_not_started(env):
    from greenhouse.dispatcher.coordinator import MISSION_MAX_QUEUE_MS

    servicer, db = env
    db.missions.save_mission('old', 'R1', ['plant_1_0'], 1, _now() - MISSION_MAX_QUEUE_MS - 1000)

    cmd = _telemetry(servicer)

    assert cmd.command == greenhouse_pb2.COMMAND_CONTINUE
    assert _status(db, 'old') == 'CANCELLED'


def test_dispatcher_restart_drops_previous_session_commands(env):
    _, db = env
    db.missions.save_mission('queued', 'R1', ['plant_1_0'], 1, _now())
    db.missions.save_mission('running', 'R2', ['plant_2_0'], 1, _now())
    db.missions.update_mission_status('running', 'RUNNING')
    db.missions.request_return_to_base('R3', 'Base', _now())

    assert db.missions.reset_missions_on_startup() == {'R1': 1, 'R2': 1, 'R3': 1}
    assert _status(db, 'queued') == 'CANCELLED'
    assert _status(db, 'running') == 'INTERRUPTED'
    servicer = GreenhouseDispatcherServicer(graph_repo=GraphRepository(db.db_path.parent / 'g.json'), db_repo=db)
    assert _telemetry(servicer, robot_id='R3').command == greenhouse_pb2.COMMAND_CONTINUE
