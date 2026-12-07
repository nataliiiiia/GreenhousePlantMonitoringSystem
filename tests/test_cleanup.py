import os
import threading
import time

from greenhouse.domain.models import DiagnosisRecord
from greenhouse.storage import DataCleaner, RobotBufferRepository, ServerDatabase
from greenhouse.storage.cleanup import DAY_MS, KIND_LOGS, start_retention_worker

NOW = 1_800_000_000_000
OLD = NOW - 40 * DAY_MS
RECENT = NOW - 2 * DAY_MS


def _setup(tmp_path):
    db = tmp_path / 'greenhouse.db'
    buffers = tmp_path / 'buffers'
    captures = tmp_path / 'captures'
    buffers.mkdir()
    captures.mkdir()
    repo = ServerDatabase(db)
    repo.init_schema()

    def img(name, ts):
        p = captures / name
        p.write_bytes(b'x' * 10)
        os.utime(p, (ts / 1000, ts / 1000))
        return str(p)

    repo.diagnoses.save_diagnoses(
        [
            DiagnosisRecord('Robot1', 'plant_1_0', OLD, 'Late Blight', 0.9, img('old.jpg', OLD)),
            DiagnosisRecord('Robot1', 'plant_1_1', RECENT, 'No Detection', 0.0, img('new.jpg', RECENT)),
        ]
    )
    buf = RobotBufferRepository('Robot2', buffers / 'Robot2_buffer.db')
    buf.init_schema()
    buf.add(DiagnosisRecord('Robot2', 'plant_2_0', OLD, 'Spider Mites', 0.7, img('buf_old.jpg', OLD)))
    img('orphan_old.jpg', OLD) 
    repo.logs.add_log('Robot1', 'стара подія', OLD)
    repo.logs.add_log('Robot1', 'нова подія', RECENT)
    repo.missions.save_mission('m_old', 'Robot1', ['plant_1_0'], 1, OLD)
    repo.missions.update_mission_status('m_old', 'COMPLETED')
    repo.missions.save_mission('m_active', 'Robot1', ['plant_1_0'], 1, OLD)  
    return DataCleaner(db, buffers, captures), repo, buf, captures


def test_older_than_removes_old_data_everywhere_but_keeps_recent_and_active(tmp_path):
    cleaner, repo, buf, captures = _setup(tmp_path)

    preview = cleaner.cleanup(to_ms=NOW - 30 * DAY_MS, dry_run=True)
    assert (preview.diagnoses, preview.images, preview.logs, preview.missions) == (2, 3, 1, 1)
    assert len(repo.diagnoses.list_diagnoses()) == 2

    result = cleaner.cleanup(to_ms=NOW - 30 * DAY_MS)
    assert (result.diagnoses, result.images, result.logs, result.missions) == (2, 3, 1, 1)
    assert [d.plant_id for d in repo.diagnoses.list_diagnoses()] == ['plant_1_1']
    assert buf.fetch_all() == []
    assert sorted(p.name for p in captures.iterdir()) == ['new.jpg']
    assert [log['message'] for log in repo.logs.list_logs()] == ['нова подія']
    assert set(repo.missions.list_latest_missions()) == {'Robot1'}
    assert repo.missions.list_latest_missions()['Robot1']['mission_id'] == 'm_active'


def test_range_and_kinds(tmp_path):
    cleaner, repo, _, captures = _setup(tmp_path)
    result = cleaner.cleanup(from_ms=RECENT - DAY_MS, to_ms=NOW, kinds={KIND_LOGS})
    assert (result.diagnoses, result.images, result.logs) == (0, 0, 1)
    assert len(repo.diagnoses.list_diagnoses()) == 2
    assert len(list(captures.iterdir())) == 4

    everything = cleaner.cleanup()
    assert everything.diagnoses == 3 and everything.images == 4
    assert cleaner.usage().diagnoses == 0


def test_shared_photo_is_kept_while_another_record_uses_it(tmp_path):
    cleaner, repo, _, captures = _setup(tmp_path)
    shared = str(captures / 'new.jpg')
    repo.diagnoses.save_diagnoses([DiagnosisRecord('Robot1', 'plant_1_2', OLD, 'Leaf Mold', 0.8, shared)])
    cleaner.cleanup(to_ms=NOW - 30 * DAY_MS)
    assert (captures / 'new.jpg').exists()


def test_retention_setting_and_worker(tmp_path):
    cleaner, repo, _, _ = _setup(tmp_path)
    assert cleaner.get_retention_days() == 0
    assert cleaner.apply_retention(now_ms=NOW) is None

    cleaner.set_retention_days(30)
    assert cleaner.get_retention_days() == 30
    result = cleaner.apply_retention(now_ms=NOW)
    assert result is not None and result.diagnoses == 2

    repo.logs.add_log('Robot1', 'very_old_event', 1000)
    stop = threading.Event()
    start_retention_worker(cleaner, repo.logs, interval_sec=60, stop_event=stop)
    deadline = time.time() + 5
    def _done():
        messages = [log['message'] for log in repo.logs.list_logs()]
        return 'very_old_event' not in messages and any(m.startswith('Автоочищення') for m in messages)

    while time.time() < deadline and not _done():
        time.sleep(0.05)
    stop.set()
    messages = [log['message'] for log in repo.logs.list_logs()]
    assert 'very_old_event' not in messages
    assert any(m.startswith('Автоочищення') for m in messages)
