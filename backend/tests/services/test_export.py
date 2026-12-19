import csv
import io
import zipfile
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.domain.interfaces import IfChange, IfSample, IfState, csv_safe
from app.domain.models import DomainEvent, EventKind, Severity
from app.infra.dbexec import DbRunner
from app.infra.interface_repo import InterfaceRepository
from app.infra.repositories import (
    CheckRepository,
    DeviceRepository,
    EventRepository,
    StatusHistoryRepository,
)
from app.services.export import PARTS, ExportService
from app.services.interfaces import (
    CHANGES_COLUMNS,
    CSV_BOM,
    TRAFFIC_COLUMNS,
    InterfaceService,
)

NOW = datetime(2026, 12, 18, 14, 5, tzinfo=UTC)
WIDE = (NOW - timedelta(days=100), NOW + timedelta(minutes=1))
HEADERS = {
    "events.csv": [
        "time_local", "time_utc", "device", "severity", "kind", "status", "previous_status",
        "message", "acknowledged",
    ],
    "status-history.csv": ["time_local", "time_utc", "device", "status"],
    "interface-changes.csv": list(CHANGES_COLUMNS),
    "interface-traffic.csv": list(TRAFFIC_COLUMNS),
    "devices.csv": [
        "name", "host", "kind", "enabled", "interval_s", "fail_threshold", "timeout_ms",
        "liveness", "liveness_port", "snmp_version", "snmp_port", "snmp_user",
        "snmp_auth_proto", "snmp_priv_proto", "snmp_secrets", "url", "notes", "checks",
        "created_utc",
    ],
}


class _Devices:
    """InterfaceService only needs `get` for its per-switch export."""

    def __init__(self, repo):
        self._repo = repo

    async def get(self, id):
        return self._repo.get(id)


class Env:
    def __init__(self, session_factory, secret_box):
        self.sf = session_factory
        self.run = DbRunner()
        self.devices = DeviceRepository(session_factory, secret_box)
        self.checks = CheckRepository(session_factory, secret_box)
        self.events = EventRepository(session_factory)
        self.history = StatusHistoryRepository(session_factory)
        self.if_repo = InterfaceRepository(session_factory)

    def service(self, *, tz=None, chunk=2000, traffic_days=14) -> ExportService:
        ifs = InterfaceService(
            self.if_repo, self.run, _Devices(self.devices), traffic_days, timedelta(days=90),
            tz=tz, clock=lambda: NOW, export_chunk=chunk,
        )
        return ExportService(
            self.events, self.history, self.devices, self.checks, ifs, self.run,
            timedelta(days=30), tz=tz, clock=lambda: NOW, export_chunk=chunk,
        ), ifs

    async def zip(self, include=None, window=WIDE, **kw):
        svc, _ = self.service(**kw)
        out = io.BytesIO()
        counts = await svc.write_zip(out, *window, set(include or PARTS))
        return zipfile.ZipFile(io.BytesIO(out.getvalue())), counts

    def event(self, device_id, message, ts, **kw):
        self.events.add(
            DomainEvent(device_id, Severity.WARNING, EventKind.STATUS_CHANGE, message, ts=ts, **kw)
        )


@pytest.fixture
def env(session_factory, secret_box):
    e = Env(session_factory, secret_box)
    yield e
    e.run.shutdown()


def rows(z: zipfile.ZipFile, name: str) -> list[list[str]]:
    text = z.read(name).decode("utf-8")
    assert text.startswith(CSV_BOM)
    return list(csv.reader(io.StringIO(text[1:], newline="")))


async def test_zip_holds_chosen_files_and_readme(env):
    env.devices.create({"name": "A", "host": "10.0.0.1"})
    z, _ = await env.zip({"events", "devices"})
    assert set(z.namelist()) == {"events.csv", "devices.csv", "README.txt"}
    assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in z.infolist())


async def test_headers_and_bom(env):
    env.devices.create({"name": "A", "host": "10.0.0.1"})
    z, _ = await env.zip()
    assert set(z.namelist()) == {*HEADERS, "README.txt"}
    for name, header in HEADERS.items():
        assert z.read(name).startswith(b"\xef\xbb\xbf")
        assert rows(z, name)[0] == header


async def test_interface_files_match_per_switch_export(env):
    did = env.devices.create({"name": "SW1", "host": "10.0.0.2"}).id
    other = env.devices.create({"name": "SW0", "host": "10.0.0.3"}).id
    t = NOW - timedelta(hours=3)
    env.if_repo.save_states(did, {1: IfState("Gi0/1", "Up", t), 2: IfState("Gi0/2", "Up", t)}, t)
    env.if_repo.save_states(other, {1: IfState("Fa0/1", "Up", t)}, t)
    env.if_repo.add_changes(other, [IfChange(1, "Fa0/1", NOW - timedelta(minutes=45), "Up", "Down", 5.0, None)])
    env.if_repo.add_samples(
        other, [IfSample(1, NOW - timedelta(minutes=2), "Up", 1.0, 1.0, 0, 0, 0, 0, None)], {}
    )
    env.if_repo.add_changes(
        did,
        [
            IfChange(1, "Gi0/1", NOW - timedelta(minutes=50), "Up", "Down", 10.0, None),
            IfChange(2, "Gi0/2", NOW - timedelta(minutes=40), "Up", "Down", 20.0, "n"),
            IfChange(1, "Gi0/1", NOW - timedelta(minutes=30), "Down", "Up", 30.0, None),
        ],
    )
    env.if_repo.add_samples(
        did,
        [
            IfSample(1, NOW - timedelta(minutes=3), "Up", 5e8, 2.5e8, 1, 2, 3, 4, 10**9),
            IfSample(2, NOW - timedelta(minutes=2), "Up", 12.5, 0.0, 0, 0, 0, 0, None),
            IfSample(1, NOW - timedelta(minutes=1), "Up", 7.0, 1.0, 0, 0, 0, 0, 10**9),
        ],
        {1: ("Gi0/1", "Uplink", 10**9)},
    )
    z, counts = await env.zip({"changes", "traffic"})
    _, ifs = env.service()
    start, end = NOW - timedelta(days=1), WIDE[1]
    for what, name in (("changes", "interface-changes.csv"), ("traffic", "interface-traffic.csv")):
        _, body = await ifs.export(did, what, None, start, end)
        text = "".join([p async for p in body])
        per_switch = list(csv.reader(io.StringIO(text.lstrip(CSV_BOM), newline="")))
        expected = per_switch[1:]
        if what == "changes":  # the per-switch export is newest first, the ZIP oldest first
            expected.reverse()
        assert [r for r in rows(z, name)[1:] if r[2] == "SW1"] == expected
        assert len(expected) == 3
    assert counts == {"interface-changes.csv": 4, "interface-traffic.csv": 4}
    # interface files go by device name: SW0 before SW1, though SW1 has the lower id
    for name in ("interface-changes.csv", "interface-traffic.csv"):
        assert [r[2] for r in rows(z, name)[1:]] == ["SW0"] + ["SW1"] * 3


async def test_devices_csv_has_no_secrets(env):
    did = env.devices.create(
        {
            "name": "R1", "host": "10.0.0.9", "snmp_version": "v2c",
            "snmp_community": "s3cret", "url": "https://admin:hunter2@r1.local/status",
        }
    ).id
    env.devices.create({"name": "R2", "host": "10.0.0.8"})
    env.checks.create(
        did,
        {"type": "http", "params": {"auth": "bearer", "headers": {"X-Key": "hdrval"}}, "secret": "tok3n"},
    )
    env.checks.create(did, {"type": "snmp_if", "params": {}, "enabled": False})
    env.checks.create(did, {"type": "ping", "params": {}})
    z, _ = await env.zip()
    blob = b"".join(z.read(n) for n in z.namelist())
    for needle in (b"s3cret", b"tok3n", b"hdrval", b"hunter2", b"admin:"):
        assert needle not in blob
    by_name = {r[0]: r for r in rows(z, "devices.csv")[1:]}
    col = HEADERS["devices.csv"].index
    assert by_name["R1"][col("snmp_secrets")] == "set"
    assert by_name["R1"][col("url")] == "https://r1.local/status"
    assert by_name["R1"][col("checks")] == "http; ping"
    assert by_name["R2"][col("snmp_secrets")] == "not set"
    assert by_name["R2"][col("checks")] == ""


async def test_traffic_clamped_to_retention(env):
    did = env.devices.create({"name": "SW1", "host": "10.0.0.2"}).id
    old, recent = NOW - timedelta(days=20), NOW - timedelta(days=2)
    env.if_repo.add_samples(
        did,
        [
            IfSample(1, old, "Up", 1.0, 1.0, 0, 0, 0, 0, None),
            IfSample(1, recent, "Up", 2.0, 2.0, 0, 0, 0, 0, None),
        ],
        {},
    )
    z, counts = await env.zip({"traffic"}, window=(NOW - timedelta(days=90), NOW))
    data = rows(z, "interface-traffic.csv")[1:]
    assert [r[1] for r in data] == [recent.strftime("%Y-%m-%dT%H:%M:%SZ")]
    assert counts == {"interface-traffic.csv": 1}
    readme = z.read("README.txt").decode()
    for line in (
        "traffic: 14 days", "status history: 30 days", "interface changes: 90 days",
        "events: until cleared",
    ):
        assert line in readme


async def test_event_of_deleted_device(env):
    did = env.devices.create({"name": "Gone", "host": "10.0.0.5"}).id
    env.event(did, "Gone is down", NOW - timedelta(hours=1))
    env.devices.delete(did)
    z, _ = await env.zip({"events"})
    (row,) = rows(z, "events.csv")[1:]
    assert row[2] == "" and row[7] == "Gone is down"


async def test_cells_are_formula_safe(env):
    name, message = '=HYPERLINK("x")', 'a,"b"\nc'
    did = env.devices.create({"name": name, "host": "10.0.0.1", "notes": "+cmd", "url": "@x"}).id
    env.event(did, message, NOW - timedelta(hours=1))
    env.event(did, "=1+1", NOW - timedelta(minutes=30))
    env.history.add(did, "UP", NOW - timedelta(hours=1))
    z, _ = await env.zip()
    ev = rows(z, "events.csv")[1:]
    assert [r[2] for r in ev] == [csv_safe(name)] * 2
    assert [r[7] for r in ev] == [csv_safe(message), csv_safe("=1+1")]
    assert rows(z, "status-history.csv")[1][2] == csv_safe(name)
    dev = rows(z, "devices.csv")[1]
    assert dev[0] == csv_safe(name) and dev[16] == "'+cmd" and dev[15] == "'@x"


async def test_rows_span_chunks(env):
    a = env.devices.create({"name": "A", "host": "10.0.0.1"}).id
    b = env.devices.create({"name": "B", "host": "10.0.0.2"}).id
    for i in range(5):
        env.event(a, f"m{i}", NOW - timedelta(hours=5 - i))
        env.history.add(b if i % 2 else a, "UP" if i % 2 else "DOWN", NOW - timedelta(hours=5 - i))
    z, counts = await env.zip({"events", "status"}, chunk=2)
    assert [r[7] for r in rows(z, "events.csv")[1:]] == [f"m{i}" for i in range(5)]
    hist = rows(z, "status-history.csv")[1:]
    assert [(r[2], r[3]) for r in hist] == [("A", "DOWN")] * 3 + [("B", "UP")] * 2
    assert counts == {"events.csv": 5, "status-history.csv": 5}


async def test_counts_and_readme_rows(env):
    a = env.devices.create({"name": "A", "host": "10.0.0.1"}).id
    env.devices.create({"name": "B", "host": "10.0.0.2"})
    env.event(a, "x\ny", NOW - timedelta(hours=1))
    env.history.add(a, "UP", NOW - timedelta(hours=1))
    start = datetime(2026, 12, 1, tzinfo=UTC)
    z, counts = await env.zip({"events", "status", "devices"}, window=(start, NOW), tz=ZoneInfo("Europe/Berlin"))
    assert counts == {"events.csv": 1, "status-history.csv": 1, "devices.csv": 2}
    readme = z.read("README.txt").decode()
    assert readme.startswith("NetPulse export")
    for line in ("events.csv: 1 rows", "status-history.csv: 1 rows", "devices.csv: 2 rows"):
        assert line in readme
    assert "interface-traffic.csv" not in readme.split("Columns")[0]
    assert "2026-12-01 01:00" in readme and "2026-12-01T00:00:00Z" in readme
    assert "Time zone: CET (UTC+01:00)" in readme.split("\r\n")
    assert "only holds what still exists" in readme
    assert "oldest first" in readme
    assert "  status-history.csv: time_local, time_utc, device, status (by device id, then oldest first)" in readme


def test_filename(env):
    svc, _ = env.service()
    name = svc.filename(datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 18, 14, 5, tzinfo=UTC))
    assert name == "netpulse-export-20261201-0000-20261218-1405.zip"


async def test_readme_orders_and_zone_offset(env):
    env.devices.create({"name": "A", "host": "10.0.0.1"})
    z, _ = await env.zip(tz=ZoneInfo("Asia/Kolkata"))
    lines = z.read("README.txt").decode().split("\r\n")
    assert "Time zone: IST (UTC+05:30)" in lines
    ends = {ln.split(":")[0].strip(): ln.rsplit("(", 1)[1] for ln in lines if ln.startswith("  ") and "(" in ln and "," in ln}
    assert ends["status-history.csv"] == "by device id, then oldest first)"
    assert ends["interface-changes.csv"] == "by device name, then oldest first)"
    assert ends["interface-traffic.csv"] == "by device name, then oldest first)"
    assert ends["events.csv"] == "oldest first)"
    assert ends["devices.csv"] == "by id)"


async def test_old_rows_follow_each_log_retention(env):
    did = env.devices.create({"name": "A", "host": "10.0.0.1"}).id
    old40, old100 = NOW - timedelta(days=40), NOW - timedelta(days=100)
    env.event(did, "old", old40)
    env.history.add(did, "DOWN", old40)
    env.history.add(did, "UP", NOW - timedelta(days=1))
    env.if_repo.add_changes(
        did,
        [
            IfChange(1, "Gi1", old100, "Up", "Down", 1.0, None),
            IfChange(1, "Gi1", NOW - timedelta(days=80), "Down", "Up", 2.0, None),
        ],
    )
    z, counts = await env.zip({"events", "status", "changes"}, window=(NOW - timedelta(days=120), NOW))
    assert [r[7] for r in rows(z, "events.csv")[1:]] == ["old"]
    assert [r[3] for r in rows(z, "status-history.csv")[1:]] == ["UP"]
    assert [r[7] for r in rows(z, "interface-changes.csv")[1:]] == ["Up"]
    assert counts["interface-changes.csv"] == 1


async def test_note_over_csv_field_limit(env):
    did = env.devices.create({"name": "A", "host": "10.0.0.1"}).id
    note = "x" * 140_000
    env.if_repo.add_changes(did, [IfChange(1, "Gi1", NOW - timedelta(hours=1), "Up", "Down", 1.0, note)])
    z, counts = await env.zip({"changes"})
    assert counts == {"interface-changes.csv": 1}
    text = z.read("interface-changes.csv").decode("utf-8")
    assert note in text
    assert "interface-changes.csv: 1 rows" in z.read("README.txt").decode()
