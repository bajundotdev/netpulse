"""Pure interface logic: status change diff, per-minute traffic rates, CSV guard.

No I/O. Datetimes are timezone-aware UTC.
"""

from dataclasses import dataclass
from datetime import datetime

RESTART_NOTE = "changed while NetPulse was stopped"

MAX_ELAPSED_S = 150.0
SPEED_TOLERANCE = 1.05  # a 64-bit rate up to 5 % over line speed is read-time jitter, kept
_WRAP_32 = 2**32
_CSV_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class IfState:
    name: str
    status: str
    since: datetime


@dataclass(frozen=True)
class IfChange:
    if_index: int
    name: str
    ts: datetime
    from_status: str
    to_status: str
    duration_prev_s: float | None
    note: str | None


def diff_states(
    prev: dict[int, IfState],
    observed: dict[int, tuple[str, str]],
    now: datetime,
    restored: bool,
) -> tuple[dict[int, IfState], list[IfChange]]:
    """Compare the last known states with a fresh observation.

    `observed` maps if_index -> (name, status). `restored` marks the first
    observation after a restart, so a change is noted as having happened while
    NetPulse was stopped.
    """
    states: dict[int, IfState] = {}
    changes: list[IfChange] = []
    for index, (name, status) in observed.items():
        old = prev.get(index)
        if old is None:
            states[index] = IfState(name, status, now)
        elif old.status == status:
            states[index] = IfState(name, status, old.since)
        else:
            states[index] = IfState(name, status, now)
            changes.append(
                IfChange(
                    if_index=index,
                    name=name,
                    ts=now,
                    from_status=old.status,
                    to_status=status,
                    duration_prev_s=(now - old.since).total_seconds(),
                    note=RESTART_NOTE if restored else None,
                )
            )
    return states, changes


@dataclass(frozen=True)
class IfCounters:
    status: str
    in_octets: int
    out_octets: int
    hc: bool
    in_err: int
    out_err: int
    in_disc: int
    out_disc: int
    speed_bps: int | None


@dataclass(frozen=True)
class CounterRead:
    ts: datetime
    uptime_ticks: int
    rows: dict[int, IfCounters]


@dataclass(frozen=True)
class IfSample:
    if_index: int
    ts: datetime
    status: str
    in_bps: float
    out_bps: float
    in_err: int
    out_err: int
    in_disc: int
    out_disc: int
    speed_bps: int | None

    def util_pct(self, bps: float) -> float | None:
        if not self.speed_bps:
            return None
        return bps / self.speed_bps * 100


def _octet_delta(prev: int, cur: int, hc: bool, speed_bps: int | None, elapsed: float) -> int | None:
    """Octets moved between two reads, or None when the delta cannot be trusted."""
    delta = cur - prev
    if delta >= 0:
        return delta
    if hc:
        return None
    delta += _WRAP_32
    if speed_bps and delta * 8 / elapsed > speed_bps:
        return None
    return delta


def rates(prev: CounterRead | None, cur: CounterRead) -> list[IfSample]:
    """Per-interface rates between two counter reads.

    Returns [] for the whole read when there is no previous read, the device
    rebooted (uptime went backwards) or the gap is longer than MAX_ELAPSED_S.
    An interface is skipped when it is new, a counter went backwards without a
    plausible 32-bit wrap, or it is down and idle in both reads.
    """
    if prev is None or cur.uptime_ticks < prev.uptime_ticks:
        return []
    elapsed = (cur.ts - prev.ts).total_seconds()
    if elapsed <= 0 or elapsed > MAX_ELAPSED_S:
        return []

    ts = cur.ts.replace(second=0, microsecond=0)
    samples: list[IfSample] = []
    for index, now in cur.rows.items():
        before = prev.rows.get(index)
        if before is None or before.hc != now.hc:
            continue  # new, or counter width changed between reads: deltas are not comparable
        d_in = _octet_delta(before.in_octets, now.in_octets, now.hc, now.speed_bps, elapsed)
        d_out = _octet_delta(before.out_octets, now.out_octets, now.hc, now.speed_bps, elapsed)
        if d_in is None or d_out is None:
            continue
        errs = (
            now.in_err - before.in_err,
            now.out_err - before.out_err,
            now.in_disc - before.in_disc,
            now.out_disc - before.out_disc,
        )
        if any(e < 0 for e in errs):
            continue
        in_bps, out_bps = d_in * 8 / elapsed, d_out * 8 / elapsed
        if now.hc and now.speed_bps and max(in_bps, out_bps) > now.speed_bps * SPEED_TOLERANCE:
            continue  # 64-bit counter cannot wrap: a rate well above line speed is a glitch
        if before.status != "up" and now.status != "up" and not d_in and not d_out and not any(errs):
            continue
        samples.append(
            IfSample(
                if_index=index,
                ts=ts,
                status=now.status,
                in_bps=in_bps,
                out_bps=out_bps,
                in_err=errs[0],
                out_err=errs[1],
                in_disc=errs[2],
                out_disc=errs[3],
                speed_bps=now.speed_bps,
            )
        )
    return samples


def csv_safe(text: str | None) -> str:
    """Neutralise spreadsheet formula injection by prefixing risky text with '."""
    if not text:
        return ""
    return "'" + text if text.startswith(_CSV_FORMULA_LEADERS) else text
