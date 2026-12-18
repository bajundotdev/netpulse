import asyncio
from datetime import UTC, datetime, timedelta

from app.domain.models import CheckConfig, CheckType, DeviceConfig, SnmpSettings
from app.monitoring import traffic as t
from app.monitoring.monitor import Monitor
from app.monitoring.snmp_client import SnmpError
from app.monitoring.traffic import TrafficSampler

S = SnmpSettings("v2c", community="public")


class FakeClient:
    def __init__(self, walks=None, uptime=1000, error=None):
        self.walks, self.uptime, self.error = walks or {}, uptime, error
        self.calls = 0

    async def get(self, host, settings, oids, timeout_ms):
        if self.error:
            raise self.error
        return {o: self.uptime for o in oids}

    async def walk(self, host, settings, base_oid, timeout_ms):
        self.calls += 1
        if self.error:
            raise self.error
        return self.walks.get(base_oid, {})


def col(base, values):
    return {f"{base}.{i}": v for i, v in values.items()}


def walks(in_octets, out_octets, hc=True, oper=None):
    w = {
        t.IF_DESCR: col(t.IF_DESCR, {1: "descr1"}),
        t.IF_NAME: col(t.IF_NAME, {1: "Gi1"}),
        t.IF_ALIAS: col(t.IF_ALIAS, {1: "uplink"}),
        t.IF_HIGH_SPEED: col(t.IF_HIGH_SPEED, {1: 1000}),
        t.IF_OPER_STATUS: col(t.IF_OPER_STATUS, {1: (oper or 1)}),
        t.IF_ADMIN_STATUS: col(t.IF_ADMIN_STATUS, {1: 1}),
    }
    hc_in, hc_out = (t.IF_HC_IN, t.IF_HC_OUT) if hc else (t.IF_IN, t.IF_OUT)
    w[hc_in] = col(hc_in, {1: in_octets})
    w[hc_out] = col(hc_out, {1: out_octets})
    return w


def make_device(did=1, enabled=True, snmp=S, checks=None):
    if checks is None:
        checks = (CheckConfig(1, CheckType.SNMP_IF, {}),)
    return DeviceConfig(id=did, name=f"d{did}", host="10.0.0.1", enabled=enabled, snmp=snmp,
                        checks=checks)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, 0, 5, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, s):
        self.now += timedelta(seconds=s)


class Sink:
    def __init__(self):
        self.calls = []

    async def __call__(self, device_id, samples, meta):
        self.calls.append((device_id, samples, meta))


async def fake_resolver(host):
    return host


def build(client, **kw):
    sink, clock = Sink(), Clock()
    sampler = TrafficSampler(client, sink, fake_resolver, clock, **kw)
    return sampler, sink, clock


async def test_two_samples_produce_rates():
    client = FakeClient(walks(1_000_000, 2_000_000), uptime=1000)
    sampler, sink, clock = build(client)
    dev = make_device()
    await sampler.sample_once(dev, "h")
    # first read: no rates, but the sink still receives the interface meta
    assert sink.calls[0][1] == []
    assert sink.calls[0][2] == {1: ("Gi1", "uplink", 1_000_000_000)}
    clock.advance(60)
    client.walks = walks(1_000_000 + 7_500_000, 2_000_000 + 15_000_000)
    client.uptime = 7000
    await sampler.sample_once(dev, "h")
    did, samples, _ = sink.calls[1]
    assert did == 1 and len(samples) == 1
    s = samples[0]
    assert s.if_index == 1 and s.status == "up"
    assert s.in_bps == 7_500_000 * 8 / 60 and s.out_bps == 15_000_000 * 8 / 60
    assert s.speed_bps == 1_000_000_000


async def test_falls_back_to_32bit_when_hc_missing():
    client = FakeClient(walks(100, 200, hc=False))
    sampler, sink, clock = build(client)
    dev = make_device()
    await sampler.sample_once(dev, "h")
    clock.advance(60)
    client.walks = walks(100 + 600, 200 + 1200, hc=False)
    client.uptime = 7000
    await sampler.sample_once(dev, "h")
    s = sink.calls[1][1][0]
    assert s.in_bps == 600 * 8 / 60 and s.out_bps == 1200 * 8 / 60


async def test_name_falls_back_to_descr_and_empty_alias_and_zero_speed_are_none():
    w = walks(1, 1)
    w[t.IF_NAME] = {}
    w[t.IF_ALIAS] = col(t.IF_ALIAS, {1: ""})
    w[t.IF_HIGH_SPEED] = col(t.IF_HIGH_SPEED, {1: 0})
    sampler, sink, _ = build(FakeClient(w))
    await sampler.sample_once(make_device(), "h")
    assert sink.calls[0][2] == {1: ("descr1", None, None)}


async def test_admin_down_is_disabled():
    w = walks(1, 1, oper=2)
    w[t.IF_ADMIN_STATUS] = col(t.IF_ADMIN_STATUS, {1: 2})
    sampler, sink, clock = build(FakeClient(w))
    dev = make_device()
    await sampler.sample_once(dev, "h")
    clock.advance(60)
    sampler._client.walks = {**w, t.IF_HC_IN: col(t.IF_HC_IN, {1: 500}),
                             t.IF_HC_OUT: col(t.IF_HC_OUT, {1: 1})}
    sampler._client.uptime = 7000
    await sampler.sample_once(dev, "h")
    assert sink.calls[1][1][0].status == "disabled"


async def test_snmp_error_skips_without_raising_and_keeps_previous():
    client = FakeClient(walks(100, 100))
    sampler, sink, clock = build(client)
    dev = make_device()
    await sampler.sample_once(dev, "h")
    client.error = SnmpError("timeout")
    clock.advance(60)
    await sampler.sample_once(dev, "h")
    assert len(sink.calls) == 1
    client.error = None
    client.walks = walks(100 + 480, 100)
    client.uptime = 7000
    clock.advance(60)  # 120 s since the last good read: still within the 150 s limit
    await sampler.sample_once(dev, "h")
    assert len(sink.calls[1][1]) == 1


async def test_device_without_if_check_is_not_sampled():
    client = FakeClient(walks(1, 1))
    sampler, _, _ = build(client, interval_s=0.01, stagger_s=0)
    for dev in (
        make_device(checks=()),
        make_device(checks=(CheckConfig(1, CheckType.SNMP_IF, {}, enabled=False),)),
        make_device(snmp=None),
        make_device(enabled=False),
    ):
        await sampler.upsert(dev)
        assert sampler._tasks == {}
    await asyncio.sleep(0.05)
    assert client.calls == 0
    await sampler.stop()


async def test_upsert_samples_periodically_and_remove_stops_task():
    client = FakeClient(walks(1, 1))
    sampler, sink, _ = build(client, interval_s=0.01, stagger_s=0)
    await sampler.upsert(make_device())
    task = sampler._tasks[1]
    for _ in range(100):
        if len(sink.calls) >= 2:
            break
        await asyncio.sleep(0.01)
    assert len(sink.calls) >= 2
    await sampler.remove(1)
    assert task.done() and 1 not in sampler._tasks and 1 not in sampler._prev
    n = len(sink.calls)
    await asyncio.sleep(0.05)
    assert len(sink.calls) == n


async def test_upsert_resets_previous_read_and_stop_cancels_all():
    client = FakeClient(walks(1, 1))
    sampler, sink, _ = build(client, interval_s=3600, stagger_s=0)
    dev = make_device()
    await sampler.upsert(dev)
    await sampler.upsert(make_device(did=2))
    for _ in range(100):
        if len(sink.calls) >= 2:
            break
        await asyncio.sleep(0.01)
    assert 1 in sampler._prev
    await sampler.upsert(dev)
    assert 1 not in sampler._prev
    tasks = list(sampler._tasks.values())
    await sampler.stop()
    assert all(x.done() for x in tasks) and sampler._tasks == {}


class FakeSampler:
    def __init__(self):
        self.calls = []

    async def upsert(self, device):
        self.calls.append(("upsert", device.id))

    async def remove(self, device_id):
        self.calls.append(("remove", device_id))

    async def stop(self):
        self.calls.append(("stop",))


async def test_monitor_upsert_and_remove_drive_sampler():
    from app.monitoring.factory import CheckerFactory
    from app.monitoring.status_store import StatusStore

    class Bus:
        async def publish(self, topic, payload):
            pass

    fake = FakeSampler()
    mon = Monitor(CheckerFactory(), StatusStore(), Bus(), resolver=fake_resolver,
                  stagger_s=0, sampler=fake)
    dev = make_device(enabled=False)
    await mon.start([dev])
    await mon.upsert(dev)
    await mon.remove(1)
    await mon.stop()
    assert fake.calls == [("upsert", 1), ("upsert", 1), ("remove", 1), ("stop",)]
