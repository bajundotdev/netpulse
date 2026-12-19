from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, text

from app.domain.interfaces import IfChange, IfSample, IfState
from app.infra.db import InterfaceChangeRow, InterfaceRow, InterfaceSampleRow, make_session_factory
from app.infra.interface_repo import InterfaceRepository
from app.infra.repositories import DeviceRepository

T = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return T + timedelta(minutes=minutes)


@pytest.fixture
def devices(session_factory, secret_box):
    return DeviceRepository(session_factory, secret_box)


@pytest.fixture
def repo(session_factory, devices):
    devices.create({"name": "A", "host": "10.0.0.1"})
    devices.create({"name": "B", "host": "10.0.0.2"})
    return InterfaceRepository(session_factory)


def sample(index, ts, in_bps=1.0, status="up", **kw):
    return IfSample(
        if_index=index, ts=ts, status=status, in_bps=in_bps, out_bps=2.0,
        in_err=kw.get("in_err", 0), out_err=0, in_disc=0, out_disc=0, speed_bps=kw.get("speed"),
    )


def change(index, ts, to="down"):
    return IfChange(index, f"Gi{index}", ts, "up", to, 60.0, None)


def test_states_round_trip(repo):
    states = {
        1: IfState("Gi1", "up", at(-10)),
        2: IfState("Gi2", "down", at(-5)),
    }
    repo.save_states(1, states, at(0))
    repo.save_states(2, {7: IfState("Fa7", "up", at(-1))}, at(0))

    loaded = repo.load_states()
    assert loaded[1] == states
    assert loaded[2] == {7: IfState("Fa7", "up", at(-1))}
    assert loaded[1][1].since.tzinfo is not None

    # replace: index 2 dropped, index 1 changed
    repo.save_states(1, {1: IfState("Gi1", "down", at(1))}, at(1))
    assert repo.load_states()[1] == {1: IfState("Gi1", "down", at(1))}


def test_save_states_keeps_alias_and_speed(repo):
    repo.save_states(1, {1: IfState("Gi1", "up", at(0))}, at(0))
    repo.add_samples(1, [sample(1, at(1))], {1: ("Gi1", "uplink", 1_000_000_000)})
    repo.save_states(1, {1: IfState("Gi1", "up", at(0))}, at(2))
    row = repo.current(1)[0]
    assert row["alias"] == "uplink"
    assert row["speed_bps"] == 1_000_000_000


def test_changes_filtered_by_index_and_range_newest_first(repo):
    repo.add_changes(1, [change(1, at(1)), change(2, at(2)), change(1, at(3)), change(1, at(9))])
    repo.add_changes(2, [change(1, at(2))])

    got = repo.changes(1, [1], at(0), at(5))
    assert [(c["if_index"], c["ts"]) for c in got] == [(1, at(3)), (1, at(1))]
    assert set(got[0]) == {
        "if_index", "name", "ts", "from_status", "to_status", "duration_prev_s", "note"
    }
    assert [c["ts"] for c in repo.changes(1, None, at(0), at(5))] == [at(3), at(2), at(1)]
    assert repo.changes(1, [], at(0), at(5)) == []


def test_samples_duplicate_minute_keeps_first(repo):
    repo.add_samples(1, [sample(1, at(1), in_bps=10.0)], {})
    repo.add_samples(1, [sample(1, at(1), in_bps=99.0), sample(1, at(2), in_bps=5.0)], {})
    rows = list(repo.iter_samples(1, None, at(0), at(5)))
    assert [(r["ts"], r["in_bps"]) for r in rows] == [(at(1), 10.0), (at(2), 5.0)]
    assert set(rows[0]) == {
        "if_index", "ts", "status", "in_bps", "out_bps", "in_err", "out_err",
        "in_disc", "out_disc", "speed_bps",
    }


def test_iter_samples_chunks_filters_and_orders(repo):
    repo.add_samples(1, [sample(i % 2 + 1, at(i)) for i in range(7)], {})
    got = list(repo.iter_samples(1, None, at(0), at(6), chunk=2))
    assert [r["ts"] for r in got] == [at(i) for i in range(7)]
    only = list(repo.iter_samples(1, [2], at(0), at(6), chunk=2))
    assert [r["ts"] for r in only] == [at(1), at(3), at(5)]


@pytest.mark.parametrize("chunk", [1, 2, 4, 5])
def test_iter_samples_chunk_splits_shared_timestamp(repo, chunk):
    # production samples share one ts across a device's interfaces
    batch = [sample(i, at(m)) for m in range(3) for i in (1, 2, 3)]
    repo.add_samples(1, batch, {})
    got = list(repo.iter_samples(1, None, at(0), at(2), chunk=chunk))
    assert [(r["ts"], r["if_index"]) for r in got] == [(at(m), i) for m in range(3) for i in (1, 2, 3)]


def test_iter_samples_pages_do_not_rescan_the_window(repo, session_factory):
    # many rows share a timestamp and straddle chunk borders; each row comes once, in order
    batch = [sample(i, at(m)) for m in range(4) for i in range(1, 6)]
    repo.add_samples(1, batch, {})
    seen: list[tuple] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if "interface_samples" in statement and statement.lstrip().startswith("SELECT"):
            seen.append(parameters)

    engine = session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        got = list(repo.iter_samples(1, None, at(0), at(3), chunk=3))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert [(r["ts"], r["if_index"]) for r in got] == [(at(m), i) for m in range(4) for i in range(1, 6)]
    # every page after the first starts at the last timestamp read, not at the window start
    lows = [p[1] for p in seen]
    assert len(set(lows)) == 4 and lows == sorted(lows)


def test_meta_ignores_unknown_index(repo):
    repo.save_states(1, {1: IfState("Gi1", "up", at(0))}, at(0))
    repo.add_samples(1, [], {1: ("Gi1-new", None, 100), 9: ("ghost", None, 1)})
    with repo._sf() as s:
        assert s.query(InterfaceRow).count() == 1
    row = repo.current(1)[0]
    assert (row["name"], row["speed_bps"]) == ("Gi1-new", 100)


def test_current_includes_latest_sample(repo):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    repo.save_states(
        1, {1: IfState("Gi1", "up", now - timedelta(hours=1)), 2: IfState("Gi2", "down", now)}, now
    )
    repo.add_samples(
        1,
        [
            sample(1, now - timedelta(minutes=3), in_bps=1.0),
            sample(1, now - timedelta(minutes=1), in_bps=7.0, in_err=4),
            sample(2, now - timedelta(minutes=10), in_bps=3.0),  # stale
        ],
        {},
    )
    rows = repo.current(1)
    assert [r["if_index"] for r in rows] == [1, 2]
    assert set(rows[0]) == {
        "if_index", "name", "alias", "speed_bps", "status", "status_since",
        "in_bps", "out_bps", "in_err", "out_err", "in_disc", "out_disc",
    }
    assert rows[0]["in_bps"] == 7.0 and rows[0]["in_err"] == 4
    assert rows[0]["status_since"] == now - timedelta(hours=1)
    assert rows[1]["in_bps"] is None and rows[1]["out_err"] is None
    assert repo.current(2) == []


def test_prune_removes_old_rows_only(repo, session_factory):
    repo.add_changes(1, [change(1, at(-100)), change(1, at(100))])
    repo.add_samples(1, [sample(1, at(-100)), sample(1, at(100))], {})
    repo.prune(at(0), at(0))
    assert [c["ts"] for c in repo.changes(1, None, at(-500), at(500))] == [at(100)]
    assert [r["ts"] for r in repo.iter_samples(1, None, at(-500), at(500))] == [at(100)]
    # separate cutoffs
    repo.add_changes(1, [change(1, at(-100))])
    repo.prune(at(-200), at(500))
    assert len(repo.changes(1, None, at(-500), at(500))) == 2
    assert list(repo.iter_samples(1, None, at(-500), at(500))) == []


def test_rows_cascade_with_device_delete(repo, devices, session_factory):
    repo.save_states(1, {1: IfState("Gi1", "up", at(0))}, at(0))
    repo.add_changes(1, [change(1, at(1))])
    repo.add_samples(1, [sample(1, at(1))], {})
    devices.delete(1)
    with session_factory() as s:
        assert s.query(InterfaceRow).count() == 0
        assert s.query(InterfaceChangeRow).count() == 0
        assert s.query(InterfaceSampleRow).count() == 0


def test_existing_database_gains_tables(tmp_path):
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE devices (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, host VARCHAR NOT NULL)"))
        conn.execute(text("INSERT INTO devices (id, name, host) VALUES (1, 'DC01', '10.0.0.1')"))
    engine.dispose()

    factory = make_session_factory(path)
    try:
        with factory() as s:
            tables = {r[0] for r in s.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
            assert {"interfaces", "interface_changes", "interface_samples"} <= tables
            assert s.execute(text("SELECT name FROM devices")).scalar() == "DC01"
    finally:
        factory.kw["bind"].dispose()


def test_record_observation_is_atomic(repo):
    states = {1: IfState("Gi1", "down", T)}
    bad = [change(1, at(0)), IfChange(2, "Gi2", at(0), "up", "down", None, None)]
    bad[1] = None  # makes the change insert fail inside the transaction
    with pytest.raises(Exception):
        repo.record_observation(1, states, bad, T)
    assert repo.load_states() == {}
    assert repo.changes(1, None, at(-1), at(1)) == []


def test_record_observation_saves_both(repo):
    repo.record_observation(1, {1: IfState("Gi1", "down", T)}, [change(1, at(0))], T)
    assert repo.load_states()[1][1].status == "down"
    assert len(repo.changes(1, None, at(-1), at(1))) == 1
