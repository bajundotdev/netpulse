from collections.abc import Callable
import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy.orm import sessionmaker

from app.api import routes, sse
from app.api.guard import OriginGuard, allowed_hosts, allowed_origins
from app.api.sse import SseBroadcaster
from app.config import REPO_ROOT, Settings
from app.infra.bus import EventBus
from app.infra.crypto import SecretBox
from app.infra.db import make_session_factory
from app.infra.dbexec import DbRunner
from app.infra.interface_repo import InterfaceRepository
from app.infra.repositories import (
    CheckRepository,
    DeviceRepository,
    DuplicateNameError,
    EventRepository,
    NotFoundError,
    StatusHistoryRepository,
)
from app.monitoring.certs import CertReader
from app.monitoring.checkers.http import HttpClientPool
from app.monitoring.checkers.status_page import fetch_status_page
from app.monitoring.factory import CheckerFactory, default_factory
from app.monitoring.monitor import Monitor
from app.monitoring.snmp_client import PysnmpClient
from app.monitoring.status_store import StatusStore
from app.monitoring.traffic import Sink as TrafficSink
from app.monitoring.traffic import TrafficSampler
from app.services.devices import DeviceService, ValidationFailed
from app.services.events import EventLogWriter, EventService
from app.services.export import ExportService
from app.services.history import HistoryService, HistoryWriter
from app.services.interfaces import InterfaceRecorder, InterfaceService

WEB_DIST = REPO_ROOT / "web" / "dist"

log = logging.getLogger(__name__)

RETENTION = timedelta(days=30)
CHANGES_RETENTION = timedelta(days=90)
PRUNE_EVERY_S = 3600


@dataclass
class Container:
    settings: Settings
    session_factory: sessionmaker
    db: DbRunner
    bus: EventBus
    store: StatusStore
    monitor: Monitor
    snmp_client: PysnmpClient
    http_pool: HttpClientPool
    broadcaster: SseBroadcaster
    devices: DeviceService
    events: EventService
    history: StatusHistoryRepository
    interfaces: InterfaceRepository
    interface_recorder: InterfaceRecorder
    interface_service: InterfaceService
    export_service: ExportService
    history_writer: HistoryWriter
    history_service: HistoryService


def _build_container(
    settings: Settings,
    factory: CheckerFactory | None,
    traffic_sampler: Callable[[TrafficSink], TrafficSampler] | None = None,
    http_pool: HttpClientPool | None = None,
) -> Container:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    box = SecretBox(settings.key_path)
    session_factory = make_session_factory(settings.db_path)
    device_repo = DeviceRepository(session_factory, box)
    check_repo = CheckRepository(session_factory, box)
    event_repo = EventRepository(session_factory)
    history_repo = StatusHistoryRepository(session_factory)
    interface_repo = InterfaceRepository(session_factory)
    db = DbRunner()

    bus = EventBus()
    store = StatusStore()
    bus.subscribe("domain_event", EventLogWriter(event_repo, bus, db).handle)
    history_writer = HistoryWriter(history_repo, db)
    bus.subscribe("status", history_writer.handle)
    interface_recorder = InterfaceRecorder(interface_repo, db)
    bus.subscribe("result", interface_recorder.handle)
    bus.subscribe("devices", interface_recorder.on_device_change)
    broadcaster = SseBroadcaster()
    for topic in ("status", "result", "event", "devices"):
        bus.subscribe(topic, partial(broadcaster.handle, topic))

    snmp_client = PysnmpClient()
    http_pool = http_pool or HttpClientPool()
    sink = interface_recorder.record_samples
    sampler = traffic_sampler(sink) if traffic_sampler else TrafficSampler(snmp_client, sink)
    monitor = Monitor(
        factory or default_factory(snmp_client, http_pool, CertReader()),
        store,
        bus,
        sampler=sampler,
    )
    devices = DeviceService(
        device_repo, check_repo, monitor, store, bus, db, partial(fetch_status_page, http_pool)
    )
    interface_service = InterfaceService(
        interface_repo, db, devices, settings.traffic_days, CHANGES_RETENTION
    )
    return Container(
        settings=settings,
        session_factory=session_factory,
        db=db,
        bus=bus,
        store=store,
        monitor=monitor,
        snmp_client=snmp_client,
        http_pool=http_pool,
        broadcaster=broadcaster,
        devices=devices,
        events=EventService(event_repo, db),
        history=history_repo,
        interfaces=interface_repo,
        interface_recorder=interface_recorder,
        interface_service=interface_service,
        export_service=ExportService(
            event_repo, history_repo, device_repo, check_repo, interface_service, db, RETENTION
        ),
        history_writer=history_writer,
        history_service=HistoryService(history_repo, device_repo, db),
    )


async def _prune(c: Container) -> None:
    now = datetime.now(UTC)
    await c.db(c.history.prune, now - RETENTION)
    await c.db(
        c.interfaces.prune,
        now - CHANGES_RETENTION,
        now - timedelta(days=c.settings.traffic_days),
    )


async def _prune_hourly(c: Container) -> None:
    while True:
        await asyncio.sleep(PRUNE_EVERY_S)
        try:
            await _prune(c)
        except Exception:
            log.exception("history prune failed")


def create_app(
    settings: Settings | None = None,
    *,
    factory: CheckerFactory | None = None,
    start_monitor: bool = True,
    traffic_sampler: Callable[[TrafficSink], TrafficSampler] | None = None,
    http_pool: HttpClientPool | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = _build_container(settings, factory, traffic_sampler, http_pool)
        app.state.container = c
        prune_task: asyncio.Task | None = None
        try:
            try:
                await _prune(c)
            except Exception:
                log.exception("history prune failed")
            prune_task = asyncio.create_task(_prune_hourly(c))
            if start_monitor:
                try:
                    # If this fails the recorder starts empty: changes made while stopped go unrecorded.
                    await c.interface_recorder.load()
                except Exception:
                    log.exception("could not load interface states")
                try:
                    last_known = await c.db(c.history.last_known_statuses)
                except Exception:
                    log.exception("could not read last known statuses")
                    last_known = {}
                await c.monitor.start(await c.devices.configs(), last_known=last_known)
            yield
        finally:
            if prune_task is not None:
                prune_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await prune_task
            await c.monitor.stop()
            try:
                devices = await c.devices.list()
                await c.history_writer.stopped([d.id for d in devices], datetime.now(UTC))
            except Exception:
                log.exception("could not record STOPPED history")
            await c.http_pool.aclose()
            c.db.shutdown()
            c.snmp_client.close()
            c.session_factory.kw["bind"].dispose()

    # Production (debug off) serves no API docs or schema and no tracebacks in error responses.
    debug = settings.debug
    app = FastAPI(
        title="NetPulse",
        lifespan=lifespan,
        debug=debug,
        docs_url="/docs" if debug else None,
        redoc_url="/redoc" if debug else None,
        openapi_url="/openapi.json" if debug else None,
    )
    hosts = allowed_hosts(settings)
    # Outermost first: an unknown Host (DNS rebinding) is refused before any Origin check.
    app.add_middleware(OriginGuard, origins=allowed_origins(hosts, settings.port))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts, www_redirect=False)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": f"{exc} not found"}, status_code=404)

    @app.exception_handler(DuplicateNameError)
    async def _duplicate(_: Request, exc: DuplicateNameError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ValidationFailed)
    async def _invalid(_: Request, exc: ValidationFailed) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Drop pydantic's `input`/`ctx`: they would echo write-only SNMP and HTTP secrets.
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    app.include_router(routes.router, prefix="/api")
    app.include_router(sse.router, prefix="/api")
    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
