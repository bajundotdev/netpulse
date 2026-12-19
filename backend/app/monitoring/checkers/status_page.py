import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence

from app.domain.models import CheckResult, CheckType
from app.domain.status_page import (
    StatusPage,
    decide,
    page_base,
    parse_summary,
)
from app.monitoring.checkers.http import USER_AGENT, HttpClientPool, check_error_reason, read_capped

STATUS_LABEL = "Service status"
SUMMARY_PATH = "/api/v2/summary.json"


class StatusPageError(Exception):
    """The page could not be judged. `reason` is the bare why; `reached` tells whether the
    vendor's server answered with something (read) or we never got an answer (reach)."""

    def __init__(self, reason: str, reached: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.reached = reached


def unknown_result(error: StatusPageError) -> CheckResult:
    """Not Down: a page we cannot reach or read says nothing about the vendor."""
    verb = "read" if error.reached else "reach"
    return CheckResult(
        CheckType.STATUS_PAGE,
        STATUS_LABEL,
        True,
        reason=f"unknown, couldn't {verb} status page ({error.reason})",
        value={"reachable": False},
        degraded=True,
    )


async def fetch_status_page(pool: HttpClientPool, url: str, timeout_ms: int) -> StatusPage:
    """Fetch and parse the vendor's summary; raises StatusPageError, never anything else."""
    # The host name is left to the client (or its proxy): no local lookup first.
    try:
        async with asyncio.timeout(timeout_ms / 1000):
            async with pool.get(True, True).stream(
                "GET",
                page_base(url) + SUMMARY_PATH,
                headers={"User-Agent": USER_AGENT},
                timeout=timeout_ms / 1000,
            ) as response:
                data = await read_capped(response)
                status = response.status_code
    except asyncio.CancelledError:
        raise
    except Exception as e:
        raise StatusPageError(check_error_reason(e, {}, None), reached=False) from None
    if status != 200:
        raise StatusPageError(f"status {status}", reached=False)
    try:
        return parse_summary(json.loads(data))
    except Exception:  # ValueError, NotAStatusPage, or RecursionError for hostile nesting
        raise StatusPageError("not a supported format", reached=True) from None


class StatusPageChecker:
    def __init__(
        self,
        url: str,
        parts: Sequence[Mapping[str, str]],
        pool: HttpClientPool,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._url = url
        self._parts = tuple(parts)
        self._pool = pool
        self._clock = clock

    async def check(self, host: str, timeout_ms: int) -> CheckResult:
        started = self._clock()
        try:
            page = await fetch_status_page(self._pool, self._url, timeout_ms)
        except StatusPageError as e:
            return unknown_result(e)
        elapsed_ms = (self._clock() - started) * 1000
        verdict = decide(page, self._parts)
        return CheckResult(
            CheckType.STATUS_PAGE,
            STATUS_LABEL,
            verdict.level != "down",
            latency_ms=elapsed_ms,
            reason=verdict.reason,
            value=verdict.value,
            degraded=verdict.level == "degraded",
        )
