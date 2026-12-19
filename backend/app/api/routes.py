import logging
import os
import tempfile
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from app.schemas import (
    CheckIn,
    CheckOut,
    DeviceIn,
    DeviceOut,
    DeviceStatusOut,
    DeviceUpdate,
    EventOut,
    HistoryOut,
    InterfaceChangeOut,
    InterfaceOut,
    InterfaceSampleOut,
    ResultOut,
    Severity,
    StatusPageIn,
    StatusPageOut,
)
from app.services.devices import DeviceService
from app.services.events import EventService
from app.services.export import ExportService, Part
from app.services.history import HistoryService
from app.services.interfaces import ExportKind, InterfaceService

log = logging.getLogger(__name__)
router = APIRouter()


def _devices(request: Request) -> DeviceService:
    return request.app.state.container.devices


def _events(request: Request) -> EventService:
    return request.app.state.container.events


def _history(request: Request) -> HistoryService:
    return request.app.state.container.history_service


def _interfaces(request: Request) -> InterfaceService:
    return request.app.state.container.interface_service


def _export(request: Request) -> ExportService:
    return request.app.state.container.export_service


_CHANGE_RANGES = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}
_SAMPLE_RANGES = {k: _CHANGE_RANGES[k] for k in ("1h", "24h", "7d")}


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts


_EXPORT_MIN = datetime(1970, 1, 2, tzinfo=UTC)
_EXPORT_MAX = datetime(2100, 1, 1, tzinfo=UTC)


def _in_export_limits(*times: datetime) -> bool:
    try:
        return all(_EXPORT_MIN <= t <= _EXPORT_MAX for t in times)
    except OverflowError:  # an offset pushes a year-1 or year-9999 date out of range
        return False


def _unlink_quietly(path: str) -> None:
    """Remove a temporary file. Windows refuses while a reader still holds it; that must
    not turn a finished download into an error."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        log.warning("could not remove temporary file %s", path, exc_info=True)


class _TempFileResponse(FileResponse):
    """Deletes its file once the response is done. Unlike `background`, this also runs when
    FileResponse returns early (bad Range header) or the request is cancelled."""

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            _unlink_quietly(self.path)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/status-page")
async def preview_status_page(data: StatusPageIn, request: Request) -> StatusPageOut:
    return await _devices(request).preview_status_page(data.url)


@router.get("/devices")
async def list_devices(request: Request) -> list[DeviceOut]:
    return await _devices(request).list()


@router.post("/devices", status_code=201)
async def create_device(data: DeviceIn, request: Request) -> DeviceOut:
    return await _devices(request).create(data)


@router.get("/devices/{device_id}")
async def get_device(device_id: int, request: Request) -> DeviceOut:
    return await _devices(request).get(device_id)


@router.put("/devices/{device_id}")
async def update_device(device_id: int, data: DeviceUpdate, request: Request) -> DeviceOut:
    return await _devices(request).update(device_id, data)


@router.delete("/devices/{device_id}", status_code=204)
async def delete_device(device_id: int, request: Request) -> Response:
    await _devices(request).delete(device_id)
    return Response(status_code=204)


@router.post("/devices/{device_id}/test")
async def test_device(device_id: int, request: Request) -> list[ResultOut]:
    return await _devices(request).test(device_id)


@router.get("/devices/{device_id}/checks")
async def list_checks(device_id: int, request: Request) -> list[CheckOut]:
    return await _devices(request).list_checks(device_id)


@router.post("/devices/{device_id}/checks", status_code=201)
async def add_check(device_id: int, data: CheckIn, request: Request) -> CheckOut:
    return await _devices(request).add_check(device_id, data)


@router.put("/checks/{check_id}")
async def update_check(check_id: int, data: CheckIn, request: Request) -> CheckOut:
    return await _devices(request).update_check(check_id, data)


@router.delete("/checks/{check_id}", status_code=204)
async def delete_check(check_id: int, request: Request) -> Response:
    await _devices(request).delete_check(check_id)
    return Response(status_code=204)


@router.get("/status")
async def status(request: Request) -> list[DeviceStatusOut]:
    return await _devices(request).status()


@router.get("/events")
async def list_events(
    request: Request,
    device_id: int | None = None,
    severity: Severity | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before_id: int | None = None,
) -> list[EventOut]:
    return await _events(request).list(device_id, severity, limit, before_id)


@router.post("/events/{event_id}/ack", status_code=204)
async def ack_event(event_id: int, request: Request) -> Response:
    await _events(request).ack(event_id)
    return Response(status_code=204)


@router.delete("/events")
async def clear_events(request: Request) -> dict[str, int]:
    return {"deleted": await _events(request).clear()}


@router.get("/history")
async def get_history(
    request: Request, range: Literal["1h", "24h", "7d"] = "24h"
) -> HistoryOut:
    return HistoryOut(**await _history(request).get(range))


@router.get("/devices/{device_id}/interfaces")
async def list_interfaces(device_id: int, request: Request) -> list[InterfaceOut]:
    return [InterfaceOut(**r) for r in await _interfaces(request).table(device_id)]


# Registered before the "/{if_index}" routes below.
@router.get("/devices/{device_id}/interfaces/export.csv")
async def export_interfaces(
    device_id: int,
    request: Request,
    what: ExportKind,
    start: datetime,
    end: datetime,
    if_index: Annotated[list[int] | None, Query(max_length=500)] = None,
) -> StreamingResponse:
    start, end = _utc(start), _utc(end)
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be before end")
    filename, body = await _interfaces(request).export(device_id, what, if_index, start, end)
    return StreamingResponse(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/devices/{device_id}/interfaces/{if_index}/changes")
async def interface_changes(
    device_id: int,
    if_index: int,
    request: Request,
    range: Literal["1h", "24h", "7d", "30d", "90d"] = "24h",
) -> list[InterfaceChangeOut]:
    rows = await _interfaces(request).changes(device_id, if_index, _CHANGE_RANGES[range])
    return [InterfaceChangeOut(**r) for r in rows]


@router.get("/devices/{device_id}/interfaces/{if_index}/samples")
async def interface_samples(
    device_id: int,
    if_index: int,
    request: Request,
    range: Literal["1h", "24h", "7d"] = "24h",
) -> list[InterfaceSampleOut]:
    rows = await _interfaces(request).samples(device_id, if_index, _SAMPLE_RANGES[range])
    return [InterfaceSampleOut(**r) for r in rows]


@router.get("/export.zip")
async def export_zip(
    request: Request,
    start: datetime,
    end: datetime,
    include: Annotated[list[Part] | None, Query()] = None,
) -> FileResponse:
    start, end = _utc(start), _utc(end)
    if not _in_export_limits(start, end):
        raise HTTPException(status_code=422, detail="dates must be between 1970 and 2100")
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be before end")
    if not include:
        raise HTTPException(status_code=422, detail="choose at least one file to export")
    service = _export(request)
    # Built on disk, not in memory. Closed before it is sent or removed: Windows cannot
    # delete an open file.
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    path = tmp.name
    try:
        try:
            await service.write_zip(tmp, start, end, set(include))
        finally:
            tmp.close()
    except BaseException:
        _unlink_quietly(path)
        raise
    return _TempFileResponse(path, media_type="application/zip", filename=service.filename(start, end))
