import csv
import io
import logging
import re
import unicodedata
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import UTC, datetime, timedelta, tzinfo
from itertools import islice
from typing import Literal

from sqlalchemy.exc import IntegrityError

from app.domain.interfaces import IfSample, IfState, csv_safe, diff_states
from app.domain.models import CheckType
from app.infra.interface_repo import InterfaceRepository
from app.services.devices import DeviceService
from app.services.events import RunDb

log = logging.getLogger(__name__)


def _is_interfaces(result: dict) -> bool:
    try:
        return CheckType(result.get("type")) is CheckType.SNMP_IF
    except ValueError:
        return False


class InterfaceRecorder:
    """Turns the 5 s interfaces check into stored interface states and a change log.

    Writes only on first sight of a device, a status change or a changed set of
    interfaces. A device's first observation after `load()` found stored states for it is
    compared with them and any change is noted as having happened while NetPulse was stopped.
    """

    def __init__(
        self,
        repo: InterfaceRepository,
        run: RunDb,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repo
        self._run = run
        self._clock = clock
        self._states: dict[int, dict[int, IfState]] = {}
        self._restored: set[int] = set()

    async def load(self) -> None:
        self._states = await self._run(self._repo.load_states)
        self._restored = set(self._states)

    async def on_device_change(self, payload: dict) -> None:
        """Forget a device's state when its id may be reused (SQLite reuses the highest id)."""
        if payload.get("change") in ("deleted", "created"):
            self._states.pop(payload["device_id"], None)
            self._restored.discard(payload["device_id"])

    async def handle(self, payload: dict) -> None:
        for result in payload.get("results", ()):
            if _is_interfaces(result) and isinstance(result.get("value"), dict):
                await self._observe(payload["device_id"], result["value"])

    async def _observe(self, device_id: int, value: dict) -> None:
        observed = {int(i): (v["name"], v["status"]) for i, v in value.items()}
        now = self._clock()
        first = device_id not in self._states
        prev = self._states.get(device_id, {})
        states, changes = diff_states(prev, observed, now, device_id in self._restored)
        statuses_same = not changes and prev.keys() == states.keys()
        if not first and statuses_same:
            self._states[device_id] = states
            self._restored.discard(device_id)
            return
        try:
            await self._run(self._repo.record_observation, device_id, states, changes, now)
        except IntegrityError:
            log.debug("device %s is gone; dropping its interface state", device_id)
            self._states.pop(device_id, None)
            self._restored.discard(device_id)
            return
        self._states[device_id] = states
        self._restored.discard(device_id)

    async def record_samples(self, device_id: int, samples: list[IfSample], meta: dict) -> None:
        await self._run(self._repo.add_samples, device_id, samples, meta)


ExportKind = Literal["changes", "traffic"]

CSV_BOM = "\ufeff"
CHANGES_COLUMNS = (
    "time_local", "time_utc", "device", "interface", "description", "if_index",
    "from_status", "to_status", "duration_in_previous_s", "note",
)
TRAFFIC_COLUMNS = (
    "time_local", "time_utc", "device", "interface", "description", "if_index", "status",
    "in_bps", "out_bps", "in_util_pct", "out_util_pct", "in_errors", "out_errors",
    "in_discards", "out_discards", "speed_bps",
)
_EXPORT_CHUNK = 2000
_FILENAME_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")


def _line(*cells: object) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerow(cells)
    return buf.getvalue()


def _num(value: float | None, digits: int | None = None) -> str:
    if value is None:
        return ""
    return str(round(value)) if digits is None else f"{value:.{digits}f}"


def _times(ts: datetime, tz: tzinfo | None) -> tuple[str, str]:
    local = ts.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    utc = ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return local, utc


class InterfaceService:
    """Queries and the CSV export behind the interface endpoints."""

    def __init__(
        self,
        repo: InterfaceRepository,
        run: RunDb,
        devices: DeviceService,
        traffic_days: int,
        changes_retention: timedelta,
        tz: tzinfo | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        export_chunk: int = _EXPORT_CHUNK,
    ) -> None:
        self._chunk = export_chunk
        self._repo = repo
        self._run = run
        self._devices = devices
        self._traffic_days = traffic_days
        self._changes_retention = changes_retention
        self._tz = tz
        self._clock = clock

    async def table(self, device_id: int) -> list[dict]:
        await self._devices.get(device_id)
        return await self._run(self._repo.current, device_id)

    async def changes(self, device_id: int, if_index: int, window: timedelta) -> list[dict]:
        await self._devices.get(device_id)
        now = self._clock()
        return await self._run(self._repo.changes, device_id, [if_index], now - window, now)

    async def samples(self, device_id: int, if_index: int, window: timedelta) -> list[dict]:
        await self._devices.get(device_id)
        now = self._clock()

        def read() -> list[dict]:
            return list(self._repo.iter_samples(device_id, [if_index], now - window, now))

        return await self._run(read)

    def retention(self, what: ExportKind) -> timedelta:
        return self._changes_retention if what == "changes" else timedelta(days=self._traffic_days)

    async def export(
        self,
        device_id: int,
        what: ExportKind,
        if_indexes: list[int] | None,
        start: datetime,
        end: datetime,
    ) -> tuple[str, AsyncIterator[str]]:
        """Filename and the streamed CSV. The device is looked up (404) before streaming
        starts; the window start is clamped to the retention of `what`."""
        device = await self._devices.get(device_id)
        start = max(start, self._clock() - self.retention(what))
        stamp = lambda t: t.astimezone(UTC).strftime("%Y%m%d-%H%M")  # noqa: E731
        folded = unicodedata.normalize("NFKD", device.name).encode("ascii", "ignore").decode()
        safe = _FILENAME_UNSAFE.sub("_", folded)
        filename = f"{safe}-interfaces-{what}-{stamp(start)}-{stamp(end)}.csv"
        return filename, self._stream(device_id, device.name, what, if_indexes, start, end)

    async def _stream(
        self,
        device_id: int,
        device_name: str,
        what: ExportKind,
        if_indexes: list[int] | None,
        start: datetime,
        end: datetime,
    ) -> AsyncIterator[str]:
        try:
            async for part in self._rows(device_id, device_name, what, if_indexes, start, end):
                yield part
        except Exception:
            log.exception("interface export failed (device %s, %s)", device_id, what)
            raise

    async def _rows(
        self,
        device_id: int,
        device_name: str,
        what: ExportKind,
        if_indexes: list[int] | None,
        start: datetime,
        end: datetime,
    ) -> AsyncIterator[str]:
        yield CSV_BOM + _line(*(CHANGES_COLUMNS if what == "changes" else TRAFFIC_COLUMNS))
        async for part, _ in self.lines(
            device_id, device_name, what, start, end, if_indexes=if_indexes, oldest_first=False
        ):
            yield part

    async def lines(
        self,
        device_id: int,
        device_name: str,
        what: ExportKind,
        start: datetime,
        end: datetime,
        *,
        if_indexes: list[int] | None = None,
        oldest_first: bool = True,
    ) -> AsyncIterator[tuple[str, int]]:
        """CSV data lines only (no BOM, no header), in chunks of whole rows, each with its row
        count (so a caller need not parse the text again). The window is not
        clamped here. Changes come newest first unless `oldest_first`; samples are always
        oldest first."""
        current = {r["if_index"]: r for r in await self._run(self._repo.current, device_id)}
        if what == "changes":
            rows = await self._run(self._repo.changes, device_id, if_indexes, start, end)
            if oldest_first:
                rows.reverse()
            for chunk in _batched(rows, self._chunk):
                yield "".join(self._change_line(device_name, current, r) for r in chunk), len(chunk)
            return
        it = self._repo.iter_samples(device_id, if_indexes, start, end, chunk=self._chunk)
        while True:
            # One chunk per hop to the DB thread; no session is held across the yields.
            chunk = await self._run(_take, it, self._chunk)
            if not chunk:
                return
            yield "".join(self._sample_line(device_name, current, r) for r in chunk), len(chunk)

    def _change_line(self, device: str, current: dict[int, dict], r: dict) -> str:
        local, utc = _times(r["ts"], self._tz)
        alias = (current.get(r["if_index"]) or {}).get("alias")
        return _line(
            local, utc, csv_safe(device), csv_safe(r["name"]), csv_safe(alias), r["if_index"],
            csv_safe(r["from_status"]), csv_safe(r["to_status"]), _num(r["duration_prev_s"]),
            csv_safe(r["note"]),
        )

    def _sample_line(self, device: str, current: dict[int, dict], r: dict) -> str:
        local, utc = _times(r["ts"], self._tz)
        cur = current.get(r["if_index"]) or {}
        sample = IfSample(**r)
        return _line(
            local, utc, csv_safe(device),
            csv_safe(cur.get("name") or f"if{r['if_index']}"), csv_safe(cur.get("alias")),
            r["if_index"], csv_safe(r["status"]), _num(r["in_bps"]), _num(r["out_bps"]),
            _num(sample.util_pct(r["in_bps"]), 1), _num(sample.util_pct(r["out_bps"]), 1),
            r["in_err"], r["out_err"], r["in_disc"], r["out_disc"], _num(r["speed_bps"]),
        )


def _take(it: Iterable[dict], n: int) -> list[dict]:
    return list(islice(it, n))


def _batched(rows: list[dict], n: int) -> Iterable[list[dict]]:
    for i in range(0, len(rows), n):
        yield rows[i : i + n]
