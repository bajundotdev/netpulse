from datetime import UTC, datetime, timedelta

from app.domain.interfaces import (
    RESTART_NOTE,
    CounterRead,
    IfCounters,
    IfSample,
    IfState,
    csv_safe,
    diff_states,
    rates,
)

T0 = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)


def counters(**kw) -> IfCounters:
    base = dict(
        status="up", in_octets=0, out_octets=0, hc=True,
        in_err=0, out_err=0, in_disc=0, out_disc=0, speed_bps=1_000_000_000,
    )
    base.update(kw)
    return IfCounters(**base)


def read(ts, ticks, **rows) -> CounterRead:
    return CounterRead(ts=ts, uptime_ticks=ticks, rows={int(k[1:]): v for k, v in rows.items()})


def test_diff_new_interface_has_no_change():
    states, changes = diff_states({}, {1: ("Gi0/1", "up")}, T0, False)
    assert changes == []
    assert states[1] == IfState("Gi0/1", "up", T0)


def test_diff_change_carries_duration():
    prev = {1: IfState("Gi0/1", "up", T0)}
    now = T0 + timedelta(minutes=5)
    states, changes = diff_states(prev, {1: ("Gi0/1", "down")}, now, False)
    assert len(changes) == 1
    c = changes[0]
    assert (c.if_index, c.name, c.ts) == (1, "Gi0/1", now)
    assert (c.from_status, c.to_status) == ("up", "down")
    assert c.duration_prev_s == 300.0
    assert c.note is None
    assert states[1].since == now and states[1].status == "down"


def test_diff_same_status_keeps_since():
    prev = {1: IfState("Gi0/1", "up", T0)}
    states, changes = diff_states(prev, {1: ("Gi0/1", "up")}, T0 + timedelta(hours=1), False)
    assert changes == []
    assert states[1].since == T0


def test_diff_after_restart_notes_it():
    prev = {1: IfState("Gi0/1", "up", T0)}
    _, changes = diff_states(prev, {1: ("Gi0/1", "down")}, T0 + timedelta(minutes=5), True)
    assert changes[0].note == RESTART_NOTE == "changed while NetPulse was stopped"


def test_diff_after_restart_without_change_is_silent():
    prev = {1: IfState("Gi0/1", "up", T0)}
    _, changes = diff_states(prev, {1: ("Gi0/1", "up")}, T0 + timedelta(minutes=5), True)
    assert changes == []


def test_rates_basic():
    prev = read(T0, 1000, i1=counters(in_octets=1_000, in_err=2))
    cur = read(T0 + timedelta(seconds=60), 7000, i1=counters(in_octets=7_501_000, in_err=5))
    [s] = rates(prev, cur)
    assert s.if_index == 1
    assert s.in_bps == 1_000_000.0
    assert s.out_bps == 0.0
    assert s.in_err == 3
    assert s.status == "up"


def test_rates_ts_floored_to_minute():
    prev = read(T0, 0, i1=counters())
    cur = read(T0 + timedelta(seconds=63, microseconds=5), 6300, i1=counters(in_octets=10))
    [s] = rates(prev, cur)
    assert s.ts == T0 + timedelta(minutes=1)


def test_rates_no_previous():
    assert rates(None, read(T0, 0, i1=counters())) == []


def test_rates_skip_on_reboot():
    prev = read(T0, 500_000, i1=counters(in_octets=10**9))
    cur = read(T0 + timedelta(seconds=60), 100, i1=counters(in_octets=5))
    assert rates(prev, cur) == []


def test_rates_skip_negative_hc_delta():
    prev = read(T0, 0, i1=counters(in_octets=1000), i2=counters(in_octets=0))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(in_octets=500), i2=counters(in_octets=60))
    assert [s.if_index for s in rates(prev, cur)] == [2]


def test_rates_skip_long_gap():
    prev = read(T0, 0, i1=counters())
    cur = read(T0 + timedelta(seconds=151), 15100, i1=counters(in_octets=100))
    assert rates(prev, cur) == []


def test_rates_interface_missing_from_prev_is_skipped():
    prev = read(T0, 0, i1=counters())
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(in_octets=60), i2=counters(in_octets=60))
    assert [s.if_index for s in rates(prev, cur)] == [1]


def test_rates_32bit_wrap():
    prev = read(T0, 0, i1=counters(hc=False, in_octets=2**32 - 1000))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(hc=False, in_octets=500))
    [s] = rates(prev, cur)
    assert s.in_bps == (1500 * 8) / 60


def test_rates_32bit_wrap_implausible():
    # counter went backwards by ~2 GB in 60 s on a 1 Mb/s link: not a real wrap
    prev = read(T0, 0, i1=counters(hc=False, in_octets=2**31, speed_bps=1_000_000))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(hc=False, in_octets=10, speed_bps=1_000_000))
    assert rates(prev, cur) == []


def test_rates_negative_error_delta_skips_interface():
    prev = read(T0, 0, i1=counters(in_err=10), i2=counters())
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(in_err=2, in_octets=60), i2=counters(in_octets=60))
    assert [s.if_index for s in rates(prev, cur)] == [2]


def test_rates_idle_down_rows_skipped():
    down = counters(status="down")
    prev = read(T0, 0, i1=down, i2=counters(status="disabled"), i3=down)
    cur = read(
        T0 + timedelta(seconds=60), 6000,
        i1=down, i2=counters(status="disabled"), i3=counters(status="down", in_err=1),
    )
    assert [s.if_index for s in rates(prev, cur)] == [3]


def test_rates_down_now_but_up_before_is_kept():
    prev = read(T0, 0, i1=counters(status="up"))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(status="down"))
    assert [s.if_index for s in rates(prev, cur)] == [1]


def test_util_pct():
    s = IfSample(1, T0, "up", 500_000_000.0, 0.0, 0, 0, 0, 0, 1_000_000_000)
    assert s.util_pct(500_000_000.0) == 50.0
    assert IfSample(1, T0, "up", 0.0, 0.0, 0, 0, 0, 0, None).util_pct(5.0) is None
    assert IfSample(1, T0, "up", 0.0, 0.0, 0, 0, 0, 0, 0).util_pct(5.0) is None


def test_csv_safe():
    assert csv_safe("=1+1") == "'=1+1"
    assert csv_safe("-x") == "'-x"
    assert csv_safe("+1") == "'+1"
    assert csv_safe("@sum") == "'@sum"
    assert csv_safe("\tx") == "'\tx"
    assert csv_safe("\rx") == "'\rx"
    assert csv_safe("Server A") == "Server A"
    assert csv_safe("") == ""
    assert csv_safe(None) == ""


def test_rates_skip_when_counter_width_changed():
    prev = read(T0, 0, i1=counters(hc=True, in_octets=10**12), i2=counters(hc=True))
    cur = read(
        T0 + timedelta(seconds=60), 6000,
        i1=counters(hc=False, in_octets=(10**12 + 600) % 2**32),
        i2=counters(hc=True, in_octets=60),
    )
    assert [s.if_index for s in rates(prev, cur)] == [2]


def test_rates_skip_hc_rate_above_line_speed():
    prev = read(T0, 0, i1=counters(), i2=counters())
    cur = read(
        T0 + timedelta(seconds=60), 6000,
        i1=counters(in_octets=10**12), i2=counters(in_octets=60),
    )
    assert [s.if_index for s in rates(prev, cur)] == [2]


def test_rates_hc_rate_slightly_above_line_speed_is_kept():
    # 3 % over 1 Gbit/s for 60 s: read-time jitter, not a glitch
    prev = read(T0, 0, i1=counters())
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(in_octets=7_725_000_000))
    assert [s.if_index for s in rates(prev, cur)] == [1]


def test_rates_hc_rate_well_above_line_speed_is_dropped():
    prev = read(T0, 0, i1=counters())
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(in_octets=8_250_000_000))
    assert rates(prev, cur) == []


def test_rates_hc_rate_above_unknown_speed_is_kept():
    prev = read(T0, 0, i1=counters(speed_bps=None))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(speed_bps=None, in_octets=10**12))
    assert len(rates(prev, cur)) == 1


def test_rates_never_negative():
    prev = read(T0, 0, i1=counters(hc=False, in_octets=5000, speed_bps=None))
    cur = read(T0 + timedelta(seconds=60), 6000, i1=counters(hc=False, in_octets=100, speed_bps=None))
    assert all(s.in_bps >= 0 and s.out_bps >= 0 for s in rates(prev, cur))
