import json

import httpx2
import pytest

from app.domain.models import CheckType
from app.monitoring.checkers.http import MAX_BODY_BYTES, HttpClientPool
from app.monitoring.checkers.status_page import (
    STATUS_LABEL,
    StatusPageChecker,
    StatusPageError,
    fetch_status_page,
    unknown_result,
)

SUMMARY_URL = "https://www.githubstatus.com/api/v2/summary.json"


def doc(indicator="none", description="All Systems Operational", components=()):
    return {
        "page": {"name": "GitHub"},
        "status": {"indicator": indicator, "description": description},
        "components": list(components),
    }


def respond(body, status=200, **kw):
    def handler(request):
        return httpx2.Response(status, json=body, **kw)

    return handler


@pytest.fixture
async def make():
    pools: list[HttpClientPool] = []

    def build(handler, url="https://www.githubstatus.com/", parts=()):
        pool = HttpClientPool(transport=httpx2.MockTransport(handler))
        pools.append(pool)
        return StatusPageChecker(url, parts, pool)

    yield build
    for p in pools:
        await p.aclose()


async def test_request_goes_to_summary_json_with_user_agent(make):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(200, json=doc())

    await make(handler, url="https://www.githubstatus.com/history?x=1").check("h", 5000)
    assert str(seen[0].url) == SUMMARY_URL
    assert seen[0].headers["User-Agent"] == "NetPulse/1.0"


async def test_none_is_ok_not_degraded_with_latency(make):
    r = await make(respond(doc())).check("h", 5000)
    assert r.type is CheckType.STATUS_PAGE and r.label == STATUS_LABEL
    assert r.ok and not r.degraded and r.latency_ms is not None
    assert r.value["reachable"] is True


async def test_minor_is_ok_and_degraded(make):
    r = await make(respond(doc("minor", "Partially Degraded Service"))).check("h", 5000)
    assert r.ok and r.degraded
    assert r.reason == "Partially Degraded Service"


async def test_critical_is_down(make):
    r = await make(respond(doc("critical", "Major System Outage"))).check("h", 5000)
    assert not r.ok and not r.degraded
    assert r.reason == "Major System Outage"


async def test_chosen_parts_decide_not_the_indicator(make):
    parts = [{"id": "a", "name": "Actions"}]
    body = doc("critical", components=[{"id": "a", "name": "Actions", "status": "operational"}])
    r = await make(respond(body), parts=parts).check("h", 5000)
    assert r.ok and not r.degraded


def refuse(request):
    raise httpx2.ConnectError("boom")


def slow_timeout(request):
    raise httpx2.ReadTimeout("slow")


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (refuse, "unknown, couldn't reach status page (refused)"),
        (slow_timeout, "unknown, couldn't reach status page (timeout)"),
        (respond({}, 404), "unknown, couldn't reach status page (status 404)"),
        (respond({}, 407), "unknown, couldn't reach status page (status 407)"),
        (respond({}, 503), "unknown, couldn't reach status page (status 503)"),
        (
            lambda request: httpx2.Response(200, text="<html>hi</html>"),
            "unknown, couldn't read status page (not a supported format)",
        ),
        (
            respond({"hello": 1}),
            "unknown, couldn't read status page (not a supported format)",
        ),
        (
            lambda request: httpx2.Response(
                200, content=b'{"a": "' + b"x" * (MAX_BODY_BYTES + 10) + b'"}'
            ),
            "unknown, couldn't read status page (not a supported format)",
        ),
    ],
)
async def test_unreachable_or_unreadable_is_degraded_never_down(make, handler, reason):
    r = await make(handler).check("h", 5000)
    assert r.ok is True and r.degraded is True and r.latency_ms is None
    assert r.value == {"reachable": False}
    assert r.reason == reason


async def test_redirect_to_a_non_200_is_unreachable(make):
    def handler(request):
        if request.url.path.endswith("summary.json"):
            return httpx2.Response(302, headers={"location": "https://x.test/login"})
        return httpx2.Response(200, text="login")

    r = await make(handler).check("h", 5000)
    assert r.degraded and "couldn't" in r.reason


async def test_fetch_reports_where_it_failed():
    pool = HttpClientPool(transport=httpx2.MockTransport(respond({}, 500)))
    with pytest.raises(StatusPageError) as err:
        await fetch_status_page(pool, "https://x.test", 1000)
    assert err.value.reason == "status 500" and err.value.reached is False
    await pool.aclose()


async def test_fetch_returns_the_parsed_page():
    pool = HttpClientPool(transport=httpx2.MockTransport(respond(doc())))
    page = await fetch_status_page(pool, "https://www.githubstatus.com", 1000)
    assert page.name == "GitHub" and page.indicator == "none"
    await pool.aclose()


def test_unknown_result_shape():
    r = unknown_result(StatusPageError("timeout", reached=False))
    assert (r.ok, r.degraded, r.latency_ms) == (True, True, None)
    assert r.type is CheckType.STATUS_PAGE and r.label == STATUS_LABEL
    assert json.dumps(r.value) == '{"reachable": false}'


@pytest.mark.parametrize("nesting", [100_000, 400_000])
async def test_deeply_nested_json_is_not_a_supported_format(nesting):
    hostile = "[" * nesting + "]" * nesting
    pool = HttpClientPool(
        transport=httpx2.MockTransport(lambda r: httpx2.Response(200, content=hostile))
    )
    try:
        with pytest.raises(StatusPageError) as caught:
            await fetch_status_page(pool, "https://www.githubstatus.com", 5000)
    finally:
        await pool.aclose()
    assert caught.value.reason == "not a supported format" and caught.value.reached
