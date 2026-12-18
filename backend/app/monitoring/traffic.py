"""Once-a-minute interface traffic sampling for SNMP devices.

One asyncio task per device reads the IF-MIB counters, computes rates against the previous
read (pure `rates`) and hands the rows to a sink (the interface recorder).
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from app.domain.interfaces import CounterRead, IfCounters, IfSample, rates
from app.domain.models import CheckType, DeviceConfig
from app.monitoring.checkers.snmp import (
    IF_ADMIN_STATUS,
    IF_DESCR,
    IF_OPER_STATUS,
    SYS_UPTIME,
    if_status,
)
from app.monitoring.resolve import ResolveError, resolve_host
from sqlalchemy.exc import IntegrityError

from app.monitoring.snmp_client import SnmpClient, SnmpError, SnmpNoSuchObject

log = logging.getLogger(__name__)

IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_ALIAS = "1.3.6.1.2.1.31.1.1.1.18"
IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"
IF_HC_IN = "1.3.6.1.2.1.31.1.1.1.6"
IF_HC_OUT = "1.3.6.1.2.1.31.1.1.1.10"
IF_IN = "1.3.6.1.2.1.2.2.1.10"
IF_OUT = "1.3.6.1.2.1.2.2.1.16"
IF_IN_DISC = "1.3.6.1.2.1.2.2.1.13"
IF_IN_ERR = "1.3.6.1.2.1.2.2.1.14"
IF_OUT_DISC = "1.3.6.1.2.1.2.2.1.19"
IF_OUT_ERR = "1.3.6.1.2.1.2.2.1.20"

# Only a column the agent does not implement may be missing; any other SNMP failure (a lost
# packet, a timeout) fails the whole read, so one read never mixes data of different quality.
_ABSENT_OK = (IF_ALIAS, IF_HIGH_SPEED, IF_HC_IN, IF_HC_OUT)
_ALWAYS = (
    IF_DESCR, IF_OPER_STATUS, IF_ADMIN_STATUS,
    IF_IN_ERR, IF_OUT_ERR, IF_IN_DISC, IF_OUT_DISC,
)
READ_TIMEOUT_S = 30.0

Sink = Callable[[int, list[IfSample], dict], Awaitable[None]]


def _by_index(column: dict[str, Any]) -> dict[int, Any]:
    return {int(oid.rsplit(".", 1)[1]): value for oid, value in column.items()}


def _int(value: Any) -> int:
    return int(value)


def is_sampled(device: DeviceConfig) -> bool:
    return (
        device.enabled
        and device.snmp is not None
        and any(c.enabled and c.type is CheckType.SNMP_IF for c in device.checks)
    )


class TrafficSampler:
    def __init__(
        self,
        client: SnmpClient,
        sink: Sink,
        resolver: Callable[[str], Awaitable[str]] = resolve_host,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        interval_s: float = 60.0,
        stagger_s: float = 30.0,
    ) -> None:
        self._client = client
        self._sink = sink
        self._resolver = resolver
        self._clock = clock
        self._interval_s = interval_s
        self._stagger_s = stagger_s
        self._tasks: dict[int, asyncio.Task] = {}
        self._prev: dict[int, CounterRead] = {}

    async def upsert(self, device: DeviceConfig) -> None:
        # Swap synchronously so concurrent calls cannot orphan a task.
        old = self._tasks.pop(device.id, None)
        if old is not None:
            old.cancel()
        self._prev.pop(device.id, None)  # the config may have changed: start a fresh baseline
        if is_sampled(device):
            self._tasks[device.id] = asyncio.create_task(self._loop(device))
        await self._reap([old])

    async def remove(self, device_id: int) -> None:
        old = self._tasks.pop(device_id, None)
        if old is not None:
            old.cancel()
        self._prev.pop(device_id, None)
        await self._reap([old])

    async def stop(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        self._prev.clear()
        for task in tasks:
            task.cancel()
        await self._reap(tasks)

    @staticmethod
    async def _reap(tasks: list[asyncio.Task | None]) -> None:
        live = [t for t in tasks if t is not None]
        if live:
            await asyncio.gather(*live, return_exceptions=True)

    async def _loop(self, device: DeviceConfig) -> None:
        await asyncio.sleep(random.uniform(0, self._stagger_s))
        loop = asyncio.get_running_loop()
        while True:
            started = loop.time()
            try:
                host = await asyncio.wait_for(
                    self._resolver(device.host), device.timeout_ms / 1000 + 1
                )
                await self.sample_once(device, host)
            except asyncio.CancelledError:
                raise
            except (ResolveError, TimeoutError) as e:
                log.debug("traffic sample skipped for %s: %s", device.name, e)
            except IntegrityError as e:
                log.debug("traffic rows for %s rejected (device deleted?): %s", device.name, e)
            except Exception:
                log.exception("traffic sample failed for %s", device.name)
            await asyncio.sleep(max(0.0, self._interval_s - (loop.time() - started)))

    async def sample_once(self, device: DeviceConfig, host: str) -> None:
        """One counter read, rates against the previous read, then the sink. A failed read is
        logged and skipped; the previous read stays for the next good one."""
        try:
            read, meta = await asyncio.wait_for(self._read(device, host), READ_TIMEOUT_S)
        except (SnmpError, TimeoutError) as e:
            log.debug("traffic read failed for %s: %s", device.name, e)
            return
        samples = rates(self._prev.get(device.id), read)
        self._prev[device.id] = read
        await self._sink(device.id, samples, meta)

    async def _read(
        self, device: DeviceConfig, host: str
    ) -> tuple[CounterRead, dict[int, tuple[str, str | None, int | None]]]:
        assert device.snmp is not None
        settings, timeout_ms = device.snmp, device.timeout_ms
        ts = self._clock()  # stamped before the walks so a slow read does not skew the rates

        async def walk(base: str) -> dict[int, Any]:
            try:
                return _by_index(await self._client.walk(host, settings, base, timeout_ms))
            except SnmpNoSuchObject:
                if base in _ABSENT_OK:
                    return {}
                raise

        async def uptime() -> int:
            got = await self._client.get(host, settings, [SYS_UPTIME], timeout_ms)
            return _int(got[SYS_UPTIME])

        try:
            async with asyncio.TaskGroup() as tg:
                tasks = {b: tg.create_task(walk(b)) for b in (*_ALWAYS, *_ABSENT_OK)}
                up = tg.create_task(uptime())
        except BaseExceptionGroup as eg:  # a failing walk cancels its siblings; surface the first
            raise eg.exceptions[0] from None
        col = {b: t.result() for b, t in tasks.items()}
        # 32-bit octet counters only for interfaces without 64-bit ones (second step).
        hc_ok = {i for i in col[IF_HC_IN] if i in col[IF_HC_OUT]}
        if any(i not in hc_ok for i in col[IF_OPER_STATUS]):
            try:
                async with asyncio.TaskGroup() as tg:
                    t_in = tg.create_task(walk(IF_IN))
                    t_out = tg.create_task(walk(IF_OUT))
            except BaseExceptionGroup as eg:
                raise eg.exceptions[0] from None
            col[IF_IN], col[IF_OUT] = t_in.result(), t_out.result()
        else:
            col[IF_IN], col[IF_OUT] = {}, {}

        rows: dict[int, IfCounters] = {}
        meta: dict[int, tuple[str, str | None, int | None]] = {}
        for index, oper in col[IF_OPER_STATUS].items():
            if index in hc_ok:
                hc, in_o, out_o = True, _int(col[IF_HC_IN][index]), _int(col[IF_HC_OUT][index])
            elif index in col[IF_IN] and index in col[IF_OUT]:
                hc, in_o, out_o = False, _int(col[IF_IN][index]), _int(col[IF_OUT][index])
            else:
                continue
            if not all(
                index in col[b] for b in (IF_IN_ERR, IF_OUT_ERR, IF_IN_DISC, IF_OUT_DISC)
            ):
                continue  # a missing error counter is not zero: skip the interface this read
            speed = _int(col[IF_HIGH_SPEED].get(index) or 0) * 1_000_000 or None
            _, status = if_status(oper, col[IF_ADMIN_STATUS].get(index, 1))
            rows[index] = IfCounters(
                status=status,
                in_octets=in_o,
                out_octets=out_o,
                hc=hc,
                in_err=_int(col[IF_IN_ERR][index]),
                out_err=_int(col[IF_OUT_ERR][index]),
                in_disc=_int(col[IF_IN_DISC][index]),
                out_disc=_int(col[IF_OUT_DISC][index]),
                speed_bps=speed,
            )
            # Same name the 5 s recorder shows (ifDescr), so the table never flips between two.
            name = str(col[IF_DESCR].get(index) or f"if{index}")
            alias = str(col[IF_ALIAS].get(index) or "") or None
            meta[index] = (name, alias, speed)
        return CounterRead(ts, up.result(), rows), meta

