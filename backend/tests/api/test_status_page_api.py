import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.monitoring.checkers.http import HttpClientPool
from app.monitoring.factory import default_factory

GH = "https://www.githubstatus.com"
PAGE = {
    "page": {"name": "GitHub"},
    "status": {"indicator": "none", "description": "All Systems Operational"},
    "components": [
        {"id": "g1", "name": "Core", "group": True, "status": "operational"},
        {"id": "a1", "name": "Actions", "group_id": "g1", "status": "operational"},
        {"id": "p1", "name": "Pages", "group_id": "g1", "status": "operational"},
        {"id": "w1", "name": "Webhooks", "status": "operational"},
    ],
}
GONE = "Couldn't read a status page at https://x.example (status 404)"


class Upstream:
    def __init__(self) -> None:
        self.mode = "ok"
        self.raw: str | None = None  # raw JSON text, for escapes json= cannot write
        self.seen: list[httpx2.Request] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.seen.append(request)
        if self.mode == "down":
            raise httpx2.ConnectError("no route")
        if self.mode == "404" or request.url.host == "x.example":
            return httpx2.Response(404)
        if self.raw is not None:
            return httpx2.Response(200, content=self.raw.encode(), headers={"content-type": "application/json"})
        return httpx2.Response(200, json=PAGE)


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def client(tmp_path, up):
    pool = HttpClientPool(transport=httpx2.MockTransport(up.handler))
    app = create_app(
        Settings(data_dir=tmp_path / "data"),
        factory=default_factory(http_pool=pool),
        start_monitor=False,
        http_pool=pool,
    )
    with TestClient(app, base_url="http://localhost") as c:
        yield c


def body(**kw):
    return {"name": "GitHub", "kind": "thirdparty", "url": GH + "/history", **kw}


def create(client, **kw):
    r = client.post("/api/devices", json=body(**kw))
    assert r.status_code == 201, r.text
    return r.json()


# ---- preview ----


def test_preview_lists_parts_with_groups(client):
    r = client.post("/api/status-page", json={"url": GH + "/history"})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "url": GH,
        "name": "GitHub",
        "description": "All Systems Operational",
        "parts": [
            {"id": "a1", "name": "Actions", "group": "Core"},
            {"id": "p1", "name": "Pages", "group": "Core"},
            {"id": "w1", "name": "Webhooks", "group": None},
        ],
    }


def test_preview_unreadable_page(client):
    r = client.post("/api/status-page", json={"url": "https://x.example/anything"})
    assert r.status_code == 422
    assert r.json()["detail"] == GONE


def test_preview_unreachable_page(client, up):
    up.mode = "down"
    r = client.post("/api/status-page", json={"url": GH})
    assert r.status_code == 422
    assert r.json()["detail"].startswith(f"Couldn't read a status page at {GH} (")


@pytest.mark.parametrize("url", ["", "ftp://x.example", "https://u:p@x.example", "nonsense"])
def test_preview_bad_address_is_a_plain_422(client, up, url):
    assert client.post("/api/status-page", json={"url": url}).status_code == 422
    assert up.seen == []


# ---- create ----


def test_create_whole_service(client):
    d = create(client)
    assert d["kind"] == "thirdparty" and d["url"] == GH and d["host"] == "www.githubstatus.com"
    assert d["liveness"] == "status_page" and d["interval_s"] == 120
    assert d["fail_threshold"] == 1 and d["status_parts"] is None


def test_create_stores_parts_with_the_vendors_names(client):
    d = create(client, status_parts=[{"id": "a1", "name": "whatever the client says"}])
    assert d["status_parts"] == [{"id": "a1", "name": "Actions"}]
    assert client.get(f"/api/devices/{d['id']}").json()["status_parts"] == [
        {"id": "a1", "name": "Actions"}
    ]


def test_create_unreadable_page_stores_nothing(client):
    r = client.post("/api/devices", json=body(url="https://x.example/a"))
    assert r.status_code == 422 and r.json()["detail"] == GONE
    assert client.get("/api/devices").json() == []


def test_create_unlisted_part(client):
    r = client.post("/api/devices", json=body(status_parts=[{"id": "zz", "name": "Gone part"}]))
    assert r.status_code == 422
    assert r.json()["detail"] == "The status page doesn't list this part: Gone part"
    assert client.get("/api/devices").json() == []


def test_create_duplicate_name_is_still_409(client):
    create(client)
    assert client.post("/api/devices", json=body()).status_code == 409


def test_other_kinds_report_no_parts(client):
    r = client.post("/api/devices", json={"name": "DC", "host": "10.0.0.1"})
    assert r.status_code == 201 and r.json()["status_parts"] is None


# ---- update ----


def test_update_without_a_change_to_url_or_parts_makes_no_request(client, up):
    d = create(client, status_parts=[{"id": "a1", "name": "Actions"}])
    up.seen.clear()
    up.mode = "down"
    url = f"/api/devices/{d['id']}"
    assert client.put(url, json={"enabled": False}).json()["enabled"] is False
    assert client.put(url, json={"name": "GH"}).json()["name"] == "GH"
    full = client.put(
        url,
        json={
            "name": "GH2",
            "kind": "thirdparty",
            "url": GH + "/",
            "status_parts": [{"id": "a1", "name": "Actions"}],
            "interval_s": 60,
            "notes": "n",
        },
    )
    assert full.status_code == 200, full.text
    assert full.json()["url"] == GH and full.json()["interval_s"] == 60
    assert up.seen == []


def test_update_new_names_for_the_same_parts_need_no_request(client, up):
    d = create(client, status_parts=[{"id": "a1", "name": "Actions"}])
    up.seen.clear()
    r = client.put(f"/api/devices/{d['id']}", json={"status_parts": [{"id": "a1", "name": "CI"}]})
    assert r.status_code == 200 and r.json()["status_parts"] == [{"id": "a1", "name": "CI"}]
    assert up.seen == []


def test_update_other_parts_are_checked_against_the_page(client, up):
    d = create(client)
    url = f"/api/devices/{d['id']}"
    r = client.put(url, json={"status_parts": [{"id": "p1", "name": "x"}]})
    assert r.status_code == 200 and r.json()["status_parts"] == [{"id": "p1", "name": "Pages"}]
    assert len(up.seen) >= 1
    bad = client.put(url, json={"status_parts": [{"id": "zz", "name": "Nope"}]})
    assert bad.status_code == 422
    assert bad.json()["detail"] == "The status page doesn't list this part: Nope"
    assert client.get(url).json()["status_parts"] == [{"id": "p1", "name": "Pages"}]


def test_update_other_parts_while_page_unreachable_is_refused(client, up):
    d = create(client)
    up.mode = "down"
    r = client.put(f"/api/devices/{d['id']}", json={"status_parts": [{"id": "p1", "name": "x"}]})
    assert r.status_code == 422 and r.json()["detail"].startswith("Couldn't read a status page")


def test_update_explicit_null_parts_clears_them_without_a_request(client, up):
    d = create(client, status_parts=[{"id": "a1", "name": "Actions"}])
    up.seen.clear()
    r = client.put(f"/api/devices/{d['id']}", json={"status_parts": None})
    assert r.status_code == 200 and r.json()["status_parts"] is None
    assert up.seen == []


def test_update_new_url_clears_parts_and_follows_host(client, up):
    d = create(client, status_parts=[{"id": "a1", "name": "Actions"}])
    r = client.put(f"/api/devices/{d['id']}", json={"url": "https://www.cloudflarestatus.com/x"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["url"] == "https://www.cloudflarestatus.com"
    assert out["host"] == "www.cloudflarestatus.com" and out["status_parts"] is None


def test_update_new_url_with_parts_checks_the_new_page(client, up):
    d = create(client)
    r = client.put(
        f"/api/devices/{d['id']}",
        json={
            "url": "https://www.cloudflarestatus.com",
            "status_parts": [{"id": "w1", "name": "x"}],
        },
    )
    assert r.status_code == 200 and r.json()["status_parts"] == [{"id": "w1", "name": "Webhooks"}]


def test_update_new_unreadable_url_changes_nothing(client):
    d = create(client)
    r = client.put(f"/api/devices/{d['id']}", json={"url": "https://x.example"})
    assert r.status_code == 422 and r.json()["detail"] == GONE
    assert client.get(f"/api/devices/{d['id']}").json()["url"] == GH


def test_update_interval_floor_and_liveness_apply_to_the_merged_result(client):
    d = create(client)
    url = f"/api/devices/{d['id']}"
    assert client.put(url, json={"interval_s": 29}).status_code == 422
    assert client.put(url, json={"liveness": "ping"}).status_code == 422
    assert client.put(url, json={"url": None}).status_code == 422
    assert client.put(url, json={"snmp": {"version": "v2c", "community": "c"}}).status_code == 422


def test_update_parts_on_another_kind_are_refused(client):
    r = client.post("/api/devices", json={"name": "DC", "host": "10.0.0.1"})
    d = r.json()
    r = client.put(f"/api/devices/{d['id']}", json={"status_parts": [{"id": "a", "name": "A"}]})
    assert r.status_code == 422
    r = client.put(f"/api/devices/{d['id']}", json={"liveness": "status_page"})
    assert r.status_code == 422


CHANGE = (
    "A third-party service can't be changed into another kind, or the reverse. "
    "Add a new device instead."
)


def test_kind_cannot_change_to_or_from_thirdparty(client):
    tp = create(client)
    other = client.post("/api/devices", json={"name": "DC", "host": "10.0.0.1"}).json()
    r = client.put(f"/api/devices/{tp['id']}", json={"kind": "server"})
    assert r.status_code == 422 and r.json()["detail"] == CHANGE
    r = client.put(
        f"/api/devices/{other['id']}",
        json={"kind": "thirdparty", "url": GH, "liveness": "status_page"},
    )
    assert r.status_code == 422 and r.json()["detail"] == CHANGE


# ---- checks and SNMP ----


def test_third_party_has_no_checks(client):
    d = create(client)
    msg = "A third-party service has no ports, HTTP or SNMP checks"
    r = client.post(f"/api/devices/{d['id']}/checks", json={"type": "tcp", "params": {"port": 22}})
    assert r.status_code == 422 and r.json()["detail"] == msg
    r = client.post(f"/api/devices/{d['id']}/checks", json={"type": "snmp_uptime"})
    assert r.status_code == 422 and r.json()["detail"] == msg


# ---- a lone surrogate in vendor text (a title cut in the middle of an emoji) ----


def raw_page(**swap):
    """PAGE as JSON text where each value in `swap` carries the escape \\ud83d."""
    doc = json.loads(json.dumps(PAGE))
    doc.update({k: v for k, v in swap.items() if k != "parts"})
    if "parts" in swap:
        doc["components"].append(swap["parts"])
    return json.dumps(doc).replace("SURR", "\\ud83d")


def test_a_cut_emoji_in_an_incident_breaks_nothing(client, up):
    up.raw = raw_page(
        incidents=[
            {
                "name": "Login broken SURR",
                "status": "investigating",
                "incident_updates": [{"body": "Looking SURR"}],
                "components": [],
            }
        ],
        status={"indicator": "critical", "description": "Critical SURR"},
    )
    assert client.post("/api/status-page", json={"url": GH}).status_code == 200
    d = create(client)
    assert client.get("/api/devices").status_code == 200

    c = client.app.state.container

    async def cycle():
        [cfg] = await c.devices.configs()
        return await c.monitor.run_cycle(cfg)

    client.portal.call(cycle)
    status = client.get("/api/status")
    assert status.status_code == 200
    row = [s for s in status.json() if s["device_id"] == d["id"]][0]
    assert row["status"] == "DOWN"
    events = client.get("/api/events")
    assert events.status_code == 200 and len(events.json()) == 1
    assert "Login broken" in events.json()[0]["message"]
    tested = client.post(f"/api/devices/{d['id']}/test")
    assert tested.status_code == 200, tested.text


def test_a_cut_emoji_in_a_part_name_breaks_nothing(client, up):
    up.raw = raw_page(
        parts={"id": "z1", "name": "Edge SURR", "status": "operational"},
    )
    pre = client.post("/api/status-page", json={"url": GH})
    assert pre.status_code == 200, pre.text
    assert any(p["id"] == "z1" for p in pre.json()["parts"])
    d = create(client, status_parts=[{"id": "z1", "name": "x"}])
    assert d["status_parts"][0]["name"].startswith("Edge")
    assert client.get("/api/devices").status_code == 200
    assert client.get(f"/api/devices/{d['id']}").status_code == 200
    assert client.post(f"/api/devices/{d['id']}/test").status_code == 200
