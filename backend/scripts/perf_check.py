"""CPU budget check: 50 devices at 5 s intervals must stay under 5 % of one core.

Runs the real app (scheduler, state machine, store, bus, SQLite, event log) with fake
checkers that sleep 20 ms and succeed, so nothing touches the network.

    cd backend && .venv/bin/python scripts/perf_check.py [seconds]
"""

import asyncio
import sys
import tempfile
import time
from pathlib import Path

import httpx2 as httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.domain.models import (  # noqa: E402
    CheckConfig,
    CheckResult,
    CheckType,
    DeviceConfig,
    SnmpSettings,
)
from app.main import create_app  # noqa: E402
from app.monitoring.factory import CheckerFactory  # noqa: E402
from app.monitoring.traffic import IF_HC_IN, IF_HC_OUT, IF_OPER_STATUS, TrafficSampler  # noqa: E402

DEVICES = 50
INTERVAL_S = 5
BUDGET_PCT = 5.0
CHECK_DELAY_S = 0.02
INTERFACES = 24


class FakeChecker:
    def __init__(self, type: CheckType, label: str) -> None:
        self.type, self.label = type, label

    async def check(self, host: str, timeout_ms: int) -> CheckResult:
        await asyncio.sleep(CHECK_DELAY_S)
        return CheckResult(self.type, self.label, True, latency_ms=CHECK_DELAY_S * 1000)


def fake_factory() -> CheckerFactory:
    factory = CheckerFactory()
    factory.register(CheckType.PING, lambda c, d: FakeChecker(CheckType.PING, "ping"))
    factory.register(
        CheckType.TCP, lambda c, d: FakeChecker(CheckType.TCP, f"tcp/{c.params['port']}")
    )
    return factory


class FakeSnmpClient:
    """No network: every device has INTERFACES up ports with growing 64-bit counters."""

    def __init__(self) -> None:
        self._octets = 0

    async def get(self, host, settings, oids, timeout_ms):
        await asyncio.sleep(0.002)
        return {o: 1000 for o in oids}

    async def walk(self, host, settings, base_oid, timeout_ms):
        await asyncio.sleep(0.002)
        self._octets += 1_000_000
        if base_oid == IF_OPER_STATUS:
            value = 1
        elif base_oid in (IF_HC_IN, IF_HC_OUT):
            value = self._octets
        else:
            return {}
        return {f"{base_oid}.{i}": value for i in range(1, INTERFACES + 1)}


async def run(duration_s: float) -> float:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Settings(data_dir=Path(tmp)), factory=fake_factory())
        async with app.router.lifespan_context(app):
            # Per-minute traffic samplers for the same 50 devices, on a fake SNMP client.
            container = app.state.container
            sampler = TrafficSampler(FakeSnmpClient(), container.interface_recorder.record_samples)
            container.monitor._sampler = sampler
            for i in range(DEVICES):
                await sampler.upsert(
                    DeviceConfig(
                        id=1000 + i, name=f"snmp-{i:02d}", host=f"10.9.0.{i + 1}",
                        snmp=SnmpSettings("v2c", community="public"),
                        checks=(CheckConfig(None, CheckType.SNMP_IF, {}),),
                    )
                )
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as api:
                for i in range(DEVICES):
                    r = await api.post(
                        "/api/devices",
                        json={
                            "name": f"dev-{i:02d}",
                            "host": f"10.0.{i // 250}.{i % 250 + 1}",
                            "interval_s": INTERVAL_S,
                            "checks": [
                                {"type": "tcp", "params": {"port": 389}},
                                {"type": "tcp", "params": {"port": 445}},
                            ],
                        },
                    )
                    r.raise_for_status()
                cpu0, wall0 = time.process_time(), time.monotonic()
                await asyncio.sleep(duration_s)
                cpu, wall = time.process_time() - cpu0, time.monotonic() - wall0
    return 100.0 * cpu / wall


def main() -> int:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    pct = asyncio.run(run(duration))
    verdict = "CPU < 5%" if pct < BUDGET_PCT else "CPU >= 5%"
    print(f"{DEVICES} devices @ {INTERVAL_S}s for {duration:.0f}s: {pct:.2f}% of one core, {verdict}")
    return 0 if pct < BUDGET_PCT else 1


if __name__ == "__main__":
    raise SystemExit(main())
