from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError

from app.domain.interfaces import RESTART_NOTE, IfState
from app.domain.models import CheckType
from app.infra.dbexec import DbRunner
from app.infra.interface_repo import InterfaceRepository
from app.infra.repositories import DeviceRepository
from app.services.interfaces import InterfaceRecorder

T0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
WIDE = (T0 - timedelta(days=1), T0 + timedelta(days=1))


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


def payload(device_id, value, type_=CheckType.SNMP_IF, ok=True):
    return {
        "device_id": device_id,
        "results": [{"type": type_, "ok": ok, "value": value}],
    }


def ifs(**status):
    return {
        int(k[1:]): {"name": f"Gi{k[1:]}", "status": s, "admin": "up"} for k, s in status.items()
    }


@pytest.fixture
def repo(session_factory, secret_box):
    devices = DeviceRepository(session_factory, secret_box)
    devices.create({"name": "A", "host": "10.0.0.1"})
    return InterfaceRepository(session_factory)


@pytest.fixture
def run():
    r = DbRunner()
    yield r
    r.shutdown()


@pytest.fixture
def clock():
    return Clock()


async def test_first_result_saves_states_without_changes(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up", i2="down")))
    assert {k: v.status for k, v in repo.load_states()[1].items()} == {1: "up", 2: "down"}
    assert repo.changes(1, None, *WIDE) == []


async def test_status_change_writes_change_and_state(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up")))
    clock.now = T0 + timedelta(seconds=60)
    await rec.handle(payload(1, ifs(i1="down")))
    [change] = repo.changes(1, None, *WIDE)
    assert (change["from_status"], change["to_status"]) == ("up", "down")
    assert change["duration_prev_s"] == 60
    assert change["note"] is None
    assert repo.load_states()[1][1].status == "down"


async def test_unchanged_result_writes_nothing(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up")))
    calls = []
    for name in ("save_states", "add_changes", "record_observation", "add_samples"):
        setattr(repo, name, lambda *a, **k: calls.append(a))
    clock.now = T0 + timedelta(seconds=5)
    await rec.handle(payload(1, ifs(i1="up")))
    assert calls == []


async def test_changed_index_set_is_persisted(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up", i2="up")))
    await rec.handle(payload(1, ifs(i1="up")))
    assert set(repo.load_states()[1]) == {1}
    assert repo.changes(1, None, *WIDE) == []


async def test_restart_with_changed_port_records_note(repo, run, clock):
    repo.save_states(1, {1: IfState("Gi1", "up", T0 - timedelta(hours=1))}, T0)
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="down")))
    [change] = repo.changes(1, None, *WIDE)
    assert change["note"] == RESTART_NOTE
    # a later change is no longer a restart change
    clock.now = T0 + timedelta(seconds=30)
    await rec.handle(payload(1, ifs(i1="up")))
    notes = sorted(c["note"] or "" for c in repo.changes(1, None, *WIDE))
    assert notes == ["", RESTART_NOTE]


async def test_restart_without_change_records_nothing(repo, run, clock):
    since = T0 - timedelta(hours=1)
    repo.save_states(1, {1: IfState("Gi1", "up", since)}, T0)
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up")))
    await rec.handle(payload(1, ifs(i1="up")))
    assert repo.changes(1, None, *WIDE) == []
    assert repo.load_states()[1][1].since == since


async def test_failed_interfaces_result_is_ignored(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, None, ok=False))
    assert repo.load_states() == {}


async def test_ok_false_with_dict_value_is_recorded(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="down"), ok=False))
    assert repo.load_states()[1][1].status == "down"


async def test_other_check_types_ignored(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up"), type_=CheckType.PING))
    assert repo.load_states() == {}


async def test_deleted_device_does_not_crash_and_is_forgotten(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(99, ifs(i1="up")))  # no such device: FK failure
    assert repo.load_states() == {}
    await rec.handle(payload(1, ifs(i1="up")))
    assert set(repo.load_states()) == {1}


async def test_failed_write_keeps_restart_note_for_retry(repo, run, clock):
    repo.save_states(1, {1: IfState("Gi1", "up", T0 - timedelta(hours=1))}, T0)
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    real = repo.record_observation
    attempts = []

    def flaky(*a):
        attempts.append(1)
        if len(attempts) == 1:
            raise OperationalError("stmt", {}, Exception("database is locked"))
        return real(*a)

    repo.record_observation = flaky
    with pytest.raises(OperationalError):
        await rec.handle(payload(1, ifs(i1="down")))
    await rec.handle(payload(1, ifs(i1="down")))
    [change] = repo.changes(1, None, *WIDE)
    assert change["note"] == RESTART_NOTE


async def test_recorder_without_load_starts_empty(repo, run, clock):
    repo.save_states(1, {1: IfState("Gi1", "up", T0 - timedelta(hours=1))}, T0)
    rec = InterfaceRecorder(repo, run, clock)  # load() never ran or failed
    await rec.handle(payload(1, ifs(i1="down")))
    assert repo.changes(1, None, *WIDE) == []
    assert repo.load_states()[1][1].status == "down"


@pytest.mark.parametrize("change", ["deleted", "created"])
async def test_device_change_drops_recorder_state_for_a_reused_id(repo, run, clock, change):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up")))
    assert 1 in rec._states
    await rec.on_device_change({"device_id": 1, "change": change})
    assert 1 not in rec._states and 1 not in rec._restored
    repo.save_states(1, {}, T0)  # the new device's rows start empty
    await rec.handle(payload(1, ifs(i1="up")))  # identical result must still be stored
    assert 1 in rec._states and repo.load_states()[1][1].status == "up"


async def test_device_update_keeps_recorder_state(repo, run, clock):
    rec = InterfaceRecorder(repo, run, clock)
    await rec.load()
    await rec.handle(payload(1, ifs(i1="up")))
    await rec.on_device_change({"device_id": 1, "change": "updated"})
    assert 1 in rec._states
