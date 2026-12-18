import csv
import io
import time
import pytest
from datetime import UTC, datetime, timedelta

from app.domain.interfaces import IfChange, IfSample, IfState

BOM = "\ufeff"
CHANGES_HEADER = [
    "time_local", "time_utc", "device", "interface", "description", "if_index",
    "from_status", "to_status", "duration_in_previous_s", "note",
]
TRAFFIC_HEADER = [
    "time_local", "time_utc", "device", "interface", "description", "if_index", "status",
    "in_bps", "out_bps", "in_util_pct", "out_util_pct", "in_errors", "out_errors",
    "in_discards", "out_discards", "speed_bps",
]


def make(client, name="SW1", host="10.0.0.2"):
    r = client.post("/api/devices", json={"name": name, "host": host, "kind": "switch"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def seed(client, device_id, alias="Uplink", now=None):
    now = now or datetime.now(UTC).replace(microsecond=0)
    repo = client.app.state.container.interfaces
    repo.save_states(
        device_id,
        {1: IfState("Gi0/1", "Up", now - timedelta(hours=2)), 2: IfState("Gi0/2", "Down", now)},
        now,
    )
    repo.add_changes(
        device_id,
        [
            IfChange(2, "Gi0/2", now - timedelta(minutes=30), "Up", "Down", 1800.4, None),
            IfChange(
                1, "Gi0/1", now - timedelta(minutes=10), "Down", "Up", None,
                "changed while NetPulse was stopped",
            ),
            IfChange(2, "Gi0/2", now - timedelta(days=3), "Down", "Up", 5.0, None),
        ],
    )
    samples = [
        IfSample(1, now - timedelta(minutes=2), "Up", 5e8, 2.5e8, 1, 2, 3, 4, 1_000_000_000),
        IfSample(1, now - timedelta(minutes=1), "Up", 1234.6, 0.0, 0, 0, 0, 0, None),
        IfSample(2, now - timedelta(minutes=1), "Down", 0.0, 0.0, 0, 0, 0, 0, 100_000_000),
    ]
    repo.add_samples(device_id, samples, {1: ("Gi0/1", alias, 1_000_000_000)})
    return now


def read_csv(resp):
    assert resp.content.startswith(BOM.encode())
    return list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))


def window(now, **kw):
    return {
        "start": (now - timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(minutes=1)).isoformat(),
        **kw,
    }


def test_interfaces_table(client):
    did = make(client)
    seed(client, did)
    body = client.get(f"/api/devices/{did}/interfaces").json()
    assert [r["if_index"] for r in body] == [1, 2]
    assert set(body[0]) == {
        "if_index", "name", "alias", "speed_bps", "status", "status_since",
        "in_bps", "out_bps", "in_err", "out_err", "in_disc", "out_disc",
    }
    assert body[0]["alias"] == "Uplink" and body[0]["status"] == "Up"
    assert body[0]["in_bps"] == 1234.6


def test_changes_and_samples_ranges(client):
    did = make(client)
    seed(client, did)
    base = f"/api/devices/{did}/interfaces"
    ch = client.get(f"{base}/2/changes").json()
    assert [c["to_status"] for c in ch] == ["Down"]  # default 24h, only if_index 2
    assert set(ch[0]) == {
        "if_index", "name", "ts", "from_status", "to_status", "duration_prev_s", "note"
    }
    assert len(client.get(f"{base}/2/changes", params={"range": "7d"}).json()) == 2
    assert len(client.get(f"{base}/2/changes", params={"range": "1h"}).json()) == 1
    assert client.get(f"{base}/2/changes", params={"range": "90d"}).status_code == 200
    sm = client.get(f"{base}/1/samples").json()
    assert [s["in_bps"] for s in sm] == [5e8, 1234.6]
    assert set(sm[0]) == {
        "if_index", "ts", "status", "in_bps", "out_bps", "in_err", "out_err",
        "in_disc", "out_disc", "speed_bps",
    }
    assert client.get(f"{base}/1/samples", params={"range": "1h"}).status_code == 200
    assert client.get(f"{base}/1/samples", params={"range": "7d"}).status_code == 200
    assert client.get(f"{base}/99/samples").json() == []
    assert client.get(f"{base}/99/changes").json() == []


def test_invalid_ranges_422(client):
    did = make(client)
    base = f"/api/devices/{did}/interfaces"
    assert client.get(f"{base}/1/changes", params={"range": "2d"}).status_code == 422
    assert client.get(f"{base}/1/samples", params={"range": "30d"}).status_code == 422


def test_unknown_device_404(client):
    now = datetime.now(UTC)
    assert client.get("/api/devices/999/interfaces").status_code == 404
    assert client.get("/api/devices/999/interfaces/1/changes").status_code == 404
    assert client.get("/api/devices/999/interfaces/1/samples").status_code == 404
    r = client.get("/api/devices/999/interfaces/export.csv", params=window(now, what="changes"))
    assert r.status_code == 404


def test_export_changes_columns_and_bom(client):
    did = make(client)
    now = seed(client, did)
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="changes"))
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    disposition = r.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="SW1-interfaces-changes-')
    rows = read_csv(r)
    assert rows[0] == CHANGES_HEADER
    assert len(rows) == 3  # 3-day-old change is outside the window; newest first
    first = rows[1]
    assert first[1].endswith("Z") and "." not in first[1]
    assert datetime.fromisoformat(first[1].replace("Z", "+00:00")) == now - timedelta(minutes=10)
    assert len(first[0]) == 19 and first[0][10] == " "
    assert first[2:] == [
        "SW1", "Gi0/1", "Uplink", "1", "Down", "Up", "", "changed while NetPulse was stopped"
    ]
    assert rows[2][8] == "1800"  # whole seconds
    assert rows[2][4] == ""  # Gi0/2 has no alias


def test_export_traffic_columns(client):
    did = make(client)
    now = seed(client, did)
    r = client.get(
        f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="traffic")
    )
    assert r.status_code == 200
    rows = read_csv(r)
    assert rows[0] == TRAFFIC_HEADER
    assert len(rows) == 4
    a, b, c = rows[1:]
    assert a[2:] == [
        "SW1", "Gi0/1", "Uplink", "1", "Up", "500000000", "250000000", "50.0", "25.0",
        "1", "2", "3", "4", "1000000000",
    ]
    assert b[7:10] == ["1235", "0", ""] and b[10] == "" and b[-1] == ""
    assert c[3] == "Gi0/2" and c[6] == "Down"


def test_export_if_index_filter(client):
    did = make(client)
    now = seed(client, did)
    r = client.get(
        f"/api/devices/{did}/interfaces/export.csv",
        params={**window(now, what="traffic"), "if_index": [2]},
    )
    assert [row[5] for row in read_csv(r)[1:]] == ["2"]


def test_export_guards_formula_and_quotes(client):
    did = make(client, name="@dev")
    alias = "=cmd|' /C calc'!A0"
    now = seed(client, did, alias=alias)
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="traffic"))
    assert read_csv(r)[1][2] == "'@dev" and read_csv(r)[1][4] == "'" + alias
    did2 = make(client, name="SW2", host="10.0.0.3")
    now = seed(client, did2, alias='Uplink, "core"')
    r = client.get(f"/api/devices/{did2}/interfaces/export.csv", params=window(now, what="changes"))
    rows = read_csv(r)
    assert rows[1][4] == 'Uplink, "core"' and len(rows[1]) == len(CHANGES_HEADER)


def test_export_bad_range_422(client):
    did = make(client)
    now = datetime.now(UTC)
    url = f"/api/devices/{did}/interfaces/export.csv"
    same = {"start": now.isoformat(), "end": now.isoformat(), "what": "changes"}
    assert client.get(url, params=same).status_code == 422
    rev = {
        "start": now.isoformat(), "end": (now - timedelta(hours=1)).isoformat(), "what": "traffic"
    }
    assert client.get(url, params=rev).status_code == 422
    assert client.get(url, params=window(now, what="bogus")).status_code == 422
    assert client.get(url, params={"what": "changes"}).status_code == 422


def test_export_naive_times_are_utc_and_clamped(client):
    did = make(client)
    now = seed(client, did)
    naive = {
        "start": (now - timedelta(days=400)).replace(tzinfo=None).isoformat(),
        "end": (now + timedelta(minutes=1)).replace(tzinfo=None).isoformat(),
        "what": "traffic",
    }
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=naive)
    assert r.status_code == 200 and len(read_csv(r)) == 4
    # filename start is clamped to the 14-day traffic retention
    name = r.headers["content-disposition"].split('filename="')[1].rstrip('"')
    clamp = (now - timedelta(days=14)).strftime("%Y%m%d")
    assert name.split("-interfaces-traffic-")[1].startswith(clamp)


def test_export_filename_safe(client):
    did = make(client, name="dc01/core")
    now = seed(client, did)
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="changes"))
    cd = r.headers["content-disposition"]
    fname = cd.split('filename="')[1].rstrip('"')
    assert "/" not in fname and fname.startswith("dc01_core-interfaces-changes-")
    assert fname.endswith(".csv")


def _service(client, tz=None, chunk=2, clock=None):
    from app.main import CHANGES_RETENTION
    from app.services.interfaces import InterfaceService

    c = client.app.state.container
    kw = {"clock": clock} if clock else {}
    return InterfaceService(
        c.interfaces, c.db, c.devices, 14, CHANGES_RETENTION, tz=tz, export_chunk=chunk, **kw
    )


def _collect(svc, did, what, start, end):
    import asyncio

    async def run():
        _, body = await svc.export(did, what, None, start, end)
        return "".join([p async for p in body])

    return asyncio.run(run())


def _dst_changes(client):
    did = make(client)
    repo = client.app.state.container.interfaces
    repo.save_states(did, {1: IfState("Gi0/1", "Up", datetime.now(UTC))}, datetime.now(UTC))
    # Europe/Berlin: +01:00 before 2026-03-29 01:00 UTC, +02:00 after.
    before = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)
    after = datetime(2026, 3, 30, 12, 0, tzinfo=UTC)
    repo.add_changes(
        did,
        [
            IfChange(1, "Gi0/1", before, "Up", "Down", None, None),
            IfChange(1, "Gi0/1", after, "Down", "Up", None, None),
        ],
    )
    return did, before, after


def _dst_rows(svc, did, before, after):
    text = _collect(svc, did, "changes", before - timedelta(days=1), after + timedelta(days=1))
    return [(r[0], r[1]) for r in list(csv.reader(io.StringIO(text.lstrip(BOM))))[1:]]


DST_EXPECTED = [
    ("2026-03-30 14:00:00", "2026-03-30T12:00:00Z"),
    ("2026-03-28 13:00:00", "2026-03-28T12:00:00Z"),
]


def _april_first():
    return datetime(2026, 4, 1, tzinfo=UTC)


def test_export_time_local_uses_each_timestamps_own_offset(client):
    from zoneinfo import ZoneInfo

    did, before, after = _dst_changes(client)
    svc = _service(client, tz=ZoneInfo("Europe/Berlin"), clock=_april_first)
    assert _dst_rows(svc, did, before, after) == DST_EXPECTED


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs time.tzset (not on Windows)")
def test_export_time_local_default_zone_follows_dst(client, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        did, before, after = _dst_changes(client)
        svc = _service(client, tz=None, clock=_april_first)
        assert _dst_rows(svc, did, before, after) == DST_EXPECTED
    finally:
        monkeypatch.undo()
        time.tzset()


def test_export_traffic_chunk_boundaries(client):
    did = make(client)
    repo = client.app.state.container.interfaces
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    repo.save_states(
        did, {i: IfState(f"Gi0/{i}", "Up", now) for i in (1, 2, 3)}, now
    )
    expected = []
    samples = []
    for m in range(3, 0, -1):  # 3 minutes x 3 interfaces = 9 rows, many sharing a ts
        for i in (1, 2, 3):
            ts = now - timedelta(minutes=m)
            samples.append(IfSample(i, ts, "Up", float(m * 10 + i), 0.0, 0, 0, 0, 0, None))
            expected.append((ts, i))
    repo.add_samples(did, samples, {})
    for chunk in (1, 2, 3, 4, 9, 10):  # incl. exact multiples of 9 rows
        svc = _service(client, chunk=chunk)
        text = _collect(svc, did, "traffic", now - timedelta(hours=1), now)
        rows = list(csv.reader(io.StringIO(text.lstrip(BOM))))
        assert rows[0] == TRAFFIC_HEADER
        got = [(datetime.fromisoformat(r[1].replace("Z", "+00:00")), int(r[5])) for r in rows[1:]]
        assert got == expected, chunk


def test_export_unknown_interface_gets_fallback_name(client):
    did = make(client)
    now = datetime.now(UTC).replace(microsecond=0)
    repo = client.app.state.container.interfaces
    sample = IfSample(7, now - timedelta(minutes=1), "Up", 1.0, 1.0, 0, 0, 0, 0, None)
    repo.add_samples(did, [sample], {})
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="traffic"))
    assert read_csv(r)[1][3] == "if7"


def test_export_filename_folds_accents(client):
    did = make(client, name="Café Sw")
    now = datetime.now(UTC)
    r = client.get(f"/api/devices/{did}/interfaces/export.csv", params=window(now, what="changes"))
    assert 'filename="Cafe_Sw-interfaces-changes-' in r.headers["content-disposition"]


def test_export_if_index_cap(client):
    did = make(client)
    now = datetime.now(UTC)
    url = f"/api/devices/{did}/interfaces/export.csv"
    ok = {**window(now, what="changes"), "if_index": list(range(500))}
    assert client.get(url, params=ok).status_code == 200
    bad = {**window(now, what="changes"), "if_index": list(range(501))}
    assert client.get(url, params=bad).status_code == 422


def test_deleting_a_device_clears_the_recorders_state(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.api.conftest import fake_factory

    with TestClient(create_app(settings, factory=fake_factory(), start_monitor=False),
                    base_url="http://localhost") as c:
        dev = c.post("/api/devices", json={"name": "sw", "host": "10.0.0.1"}).json()
        recorder = c.app.state.container.interface_recorder
        recorder._states[dev["id"]] = {}
        assert c.delete(f"/api/devices/{dev['id']}").status_code in (200, 204)
        assert dev["id"] not in recorder._states
