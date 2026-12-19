import asyncio
import re
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from typing import BinaryIO, Literal

from app.domain.interfaces import csv_safe
from app.infra.repositories import (
    CheckRepository,
    DeviceRepository,
    EventRepository,
    StatusHistoryRepository,
)
from app.services.events import RunDb
from app.services.interfaces import (
    CHANGES_COLUMNS,
    CSV_BOM,
    TRAFFIC_COLUMNS,
    InterfaceService,
    _line,
    _times,
)

Part = Literal["events", "status", "changes", "traffic", "devices"]
PARTS: tuple[Part, ...] = ("events", "status", "changes", "traffic", "devices")

_EVENT_COLUMNS = (
    "time_local", "time_utc", "device", "severity", "kind", "status", "previous_status",
    "message", "acknowledged",
)
_STATUS_COLUMNS = ("time_local", "time_utc", "device", "status")
_DEVICE_COLUMNS = (
    "name", "host", "kind", "enabled", "interval_s", "fail_threshold", "timeout_ms", "liveness",
    "liveness_port", "snmp_version", "snmp_port", "snmp_user", "snmp_auth_proto",
    "snmp_priv_proto", "snmp_secrets", "url", "notes", "checks", "created_utc",
)
_FILES: dict[Part, tuple[str, tuple[str, ...], str]] = {
    "events": ("events.csv", _EVENT_COLUMNS, "oldest first"),
    "status": ("status-history.csv", _STATUS_COLUMNS, "by device id, then oldest first"),
    "changes": ("interface-changes.csv", CHANGES_COLUMNS, "by device name, then oldest first"),
    "traffic": ("interface-traffic.csv", TRAFFIC_COLUMNS, "by device name, then oldest first"),
    "devices": ("devices.csv", _DEVICE_COLUMNS, "by id"),
}
_USERINFO = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*://)[^/?#]*@")


def _strip_userinfo(url: str | None) -> str | None:
    """Drop `user:password@` so a URL never carries credentials into the export."""
    return _USERINFO.sub(r"\1", url) if url else url


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def _emit(fh, text: str) -> None:
    fh.write(text.encode("utf-8"))


class ExportService:
    """Writes the master export: one ZIP of CSV files plus README.txt. Interface rows come
    from InterfaceService, so they match its per-switch export."""

    def __init__(
        self,
        events: EventRepository,
        history: StatusHistoryRepository,
        devices: DeviceRepository,
        checks: CheckRepository,
        interfaces: InterfaceService,
        run: RunDb,
        history_retention: timedelta,
        tz: tzinfo | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        export_chunk: int = 2000,
    ) -> None:
        self._events = events
        self._history = history
        self._devices = devices
        self._checks = checks
        self._interfaces = interfaces
        self._run = run
        self._history_retention = history_retention
        self._tz = tz
        self._clock = clock
        self._chunk = export_chunk

    def filename(self, start: datetime, end: datetime) -> str:
        stamp = lambda t: t.astimezone(UTC).strftime("%Y%m%d-%H%M")  # noqa: E731
        return f"netpulse-export-{stamp(start)}-{stamp(end)}.zip"

    async def write_zip(
        self, out: BinaryIO, start: datetime, end: datetime, include: set[Part]
    ) -> dict[str, int]:
        """Write the chosen files and README.txt; returns the row count per CSV file."""
        now = self._clock()
        devices = await self._run(self._read_devices)
        names = {row.id: row.name for row, _, _ in devices}
        counts: dict[str, int] = {}
        zf = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
        try:
            for part in PARTS:
                if part not in include:
                    continue
                name, columns, _ = _FILES[part]
                counts[name] = await self._write_entry(
                    zf, name, columns, self._rows(part, start, end, now, names, devices)
                )
            readme = self._readme(start, end, now, counts)
            await self._write_entry(zf, "README.txt", None, self._text(readme))
        finally:
            await asyncio.to_thread(zf.close)
        return counts

    async def _write_entry(self, zf: zipfile.ZipFile, name: str, columns, chunks) -> int:
        """One ZIP entry, opened, filled chunk by chunk and closed before the next starts."""
        fh = await asyncio.to_thread(zf.open, name, "w", force_zip64=True)
        rows = 0
        try:
            if columns is None:
                async for text in chunks:
                    await asyncio.to_thread(fh.write, text.encode("utf-8"))
            else:
                await asyncio.to_thread(_emit, fh, CSV_BOM + _line(*columns))
                async for text, n in chunks:  # whole CSV rows and how many there are
                    await asyncio.to_thread(_emit, fh, text)
                    rows += n
        finally:
            await asyncio.to_thread(fh.close)
        return rows

    @staticmethod
    async def _text(text: str):
        yield text

    def _rows(self, part: Part, start, end, now, names, devices):
        if part == "events":
            return self._event_chunks(start, end, names)
        if part == "status":
            return self._status_chunks(start, end, now, names)
        if part == "devices":
            return self._device_chunks(devices)
        return self._interface_chunks(part, start, end, now, devices)

    async def _event_chunks(self, start, end, names):
        after_id = 0
        while True:
            page = await self._run(self._events.page, start, end, after_id, self._chunk)
            if page:
                after_id = page[-1]["id"]
                yield "".join(self._event_line(r, names) for r in page), len(page)
            if len(page) < self._chunk:
                return

    def _event_line(self, r: dict, names: dict[int, str]) -> str:
        local, utc = _times(r["ts"], self._tz)
        return _line(
            local, utc, csv_safe(names.get(r["device_id"])), csv_safe(r["severity"]),
            csv_safe(r["kind"]), csv_safe(r["status"]), csv_safe(r["previous_status"]),
            csv_safe(r["message"]), _yes(r["acknowledged"]),
        )

    async def _status_chunks(self, start, end, now, names):
        start = max(start, now - self._history_retention)
        after = None
        while True:
            page = await self._run(self._history.page, start, end, after, self._chunk)
            if page:
                last = page[-1]
                after = (last["device_id"], last["ts"], last["id"])
                yield "".join(self._status_line(r, names) for r in page), len(page)
            if len(page) < self._chunk:
                return

    def _status_line(self, r: dict, names: dict[int, str]) -> str:
        local, utc = _times(r["ts"], self._tz)
        return _line(local, utc, csv_safe(names.get(r["device_id"])), csv_safe(r["status"]))

    async def _interface_chunks(self, what, start, end, now, devices):
        start = max(start, now - self._interfaces.retention(what))
        for row in sorted((d for d, _, _ in devices), key=lambda d: d.name):
            async for text, n in self._interfaces.lines(row.id, row.name, what, start, end):
                yield text, n

    def _read_devices(self) -> list[tuple]:
        """Devices with their secret flags and enabled check types: decrypts, so DB thread."""
        return [
            (
                row,
                self._devices.secret_flags(row),
                [c.type for c in self._checks.list_for_device(row.id) if c.enabled],
            )
            for row in self._devices.list()
        ]

    async def _device_chunks(self, devices):
        for i in range(0, len(devices), self._chunk):
            batch = devices[i : i + self._chunk]
            yield "".join(self._device_line(*d) for d in batch), len(batch)

    def _device_line(self, row, flags: dict[str, bool], check_types: list[str]) -> str:
        return _line(
            csv_safe(row.name), csv_safe(row.host), csv_safe(row.kind), _yes(row.enabled),
            row.interval_s, row.fail_threshold, row.timeout_ms, csv_safe(row.liveness),
            row.liveness_port if row.liveness_port is not None else "",
            csv_safe(row.snmp_version), row.snmp_port, csv_safe(row.snmp_user),
            csv_safe(row.snmp_auth_proto), csv_safe(row.snmp_priv_proto),
            "set" if any(flags.values()) else "not set",
            csv_safe(_strip_userinfo(row.url)), csv_safe(row.notes),
            csv_safe("; ".join(check_types)),
            row.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def _zone(self, now: datetime) -> str:
        """Zone name and its UTC offset at export time, such as `PST (UTC-08:00)`."""
        local = now.astimezone(self._tz)
        off = local.strftime("%z")
        return f"{local.tzname()} (UTC{off[:3]}:{off[3:]})"

    def _readme(self, start: datetime, end: datetime, now: datetime, counts: dict[str, int]) -> str:
        def when(t: datetime) -> str:
            local, utc = _times(t, self._tz)
            return f"{local} (local) / {utc}"

        days = lambda d: f"{d.days} days"  # noqa: E731
        lines = [
            "NetPulse export",
            "",
            f"Period: {when(start)} to {when(end)}",
            f"Generated: {when(now)}",
            f"Time zone: {self._zone(now)}",
            "",
            "How long each log is kept:",
            "  events: until cleared",
            f"  status history: {days(self._history_retention)}",
            f"  interface changes: {days(self._interfaces.retention('changes'))}",
            f"  traffic: {days(self._interfaces.retention('traffic'))}",
            "A period reaching further back than that only holds what still exists.",
            "",
            "Files:",
            *(f"  {name}: {n} rows" for name, n in counts.items()),
            *(
                ["  devices.csv lists every device, whatever the period."]
                if "devices.csv" in counts
                else []
            ),
            "",
            "Columns:",
            *(
                f"  {name}: {', '.join(columns)} ({order})"
                for name, columns, order in (_FILES[p] for p in PARTS)
                if name in counts
            ),
            "",
        ]
        return "\r\n".join(lines)
