from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import sessionmaker

from app.domain.interfaces import IfChange, IfSample, IfState
from app.infra.db import InterfaceChangeRow, InterfaceRow, InterfaceSampleRow
from app.infra.repositories import _naive_utc

# A sample older than this is not "current" traffic.
CURRENT_SAMPLE_MAX_AGE = timedelta(minutes=5)

_SAMPLE_FIELDS = (
    "if_index", "ts", "status", "in_bps", "out_bps",
    "in_err", "out_err", "in_disc", "out_disc", "speed_bps",
)


def _aware(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC)


class InterfaceRepository:
    """Interface state, change log and per-minute samples.

    Timestamps are stored naive UTC and returned aware UTC.
    """

    def __init__(self, session_factory: sessionmaker):
        self._sf = session_factory

    def load_states(self) -> dict[int, dict[int, IfState]]:
        out: dict[int, dict[int, IfState]] = {}
        with self._sf() as s:
            for r in s.scalars(select(InterfaceRow)):
                out.setdefault(r.device_id, {})[r.if_index] = IfState(
                    r.name, r.status, _aware(r.status_since)
                )
        return out

    def save_states(self, device_id: int, states: dict[int, IfState], now: datetime) -> None:
        """Make the device's interface rows exactly `states`, keeping stored alias and speed."""
        with self._sf() as s:
            self._save_states(s, device_id, states, now)
            s.commit()

    def record_observation(
        self, device_id: int, states: dict[int, IfState], changes: list[IfChange], now: datetime
    ) -> None:
        """save_states and add_changes in one transaction: both land or neither."""
        with self._sf() as s:
            self._save_states(s, device_id, states, now)
            self._add_changes(s, device_id, changes)
            s.commit()

    @staticmethod
    def _save_states(s, device_id: int, states: dict[int, IfState], now: datetime) -> None:
        updated = _naive_utc(now)
        existing = {
            r.if_index: r
            for r in s.scalars(select(InterfaceRow).where(InterfaceRow.device_id == device_id))
        }
        for index, row in existing.items():
            if index not in states:
                s.delete(row)
        for index, st in states.items():
            row = existing.get(index)
            if row is None:
                s.add(
                    InterfaceRow(
                        device_id=device_id, if_index=index, name=st.name, status=st.status,
                        status_since=_naive_utc(st.since), updated_at=updated,
                    )
                )
            else:
                row.name = st.name
                row.status = st.status
                row.status_since = _naive_utc(st.since)
                row.updated_at = updated

    def add_changes(self, device_id: int, changes: list[IfChange]) -> None:
        if not changes:
            return
        with self._sf() as s:
            self._add_changes(s, device_id, changes)
            s.commit()

    @staticmethod
    def _add_changes(s, device_id: int, changes: list[IfChange]) -> None:
        s.add_all(
            InterfaceChangeRow(
                device_id=device_id, if_index=c.if_index, name=c.name, ts=_naive_utc(c.ts),
                from_status=c.from_status, to_status=c.to_status,
                duration_prev_s=c.duration_prev_s, note=c.note,
            )
            for c in changes
        )

    def add_samples(
        self,
        device_id: int,
        samples: list[IfSample],
        meta: dict[int, tuple[str, str | None, int | None]],
    ) -> None:
        """Insert samples (a repeated minute keeps the first) and refresh name, alias and
        speed of interfaces that already have a row; unknown indexes in `meta` are ignored."""
        with self._sf() as s:
            if samples:
                rows = [
                    {
                        "device_id": device_id, "if_index": x.if_index, "ts": _naive_utc(x.ts),
                        "status": x.status, "in_bps": x.in_bps, "out_bps": x.out_bps,
                        "in_err": x.in_err, "out_err": x.out_err, "in_disc": x.in_disc,
                        "out_disc": x.out_disc, "speed_bps": x.speed_bps,
                    }
                    for x in samples
                ]
                s.execute(sqlite_insert(InterfaceSampleRow).on_conflict_do_nothing(), rows)
            if meta:
                for r in s.scalars(
                    select(InterfaceRow).where(
                        InterfaceRow.device_id == device_id, InterfaceRow.if_index.in_(list(meta))
                    )
                ):
                    r.name, r.alias, r.speed_bps = meta[r.if_index]
            s.commit()

    def current(self, device_id: int) -> list[dict]:
        floor = _naive_utc(datetime.now(UTC) - CURRENT_SAMPLE_MAX_AGE)
        newest = (
            select(
                InterfaceSampleRow.if_index,
                InterfaceSampleRow.in_bps,
                InterfaceSampleRow.out_bps,
                InterfaceSampleRow.in_err,
                InterfaceSampleRow.out_err,
                InterfaceSampleRow.in_disc,
                InterfaceSampleRow.out_disc,
                func.row_number()
                .over(
                    partition_by=InterfaceSampleRow.if_index,
                    order_by=InterfaceSampleRow.ts.desc(),
                )
                .label("rn"),
            )
            .where(InterfaceSampleRow.device_id == device_id, InterfaceSampleRow.ts >= floor)
            .subquery()
        )
        latest = {}
        with self._sf() as s:
            for r in s.execute(select(newest).where(newest.c.rn == 1)):
                latest[r.if_index] = r
            out = []
            rows = s.scalars(
                select(InterfaceRow)
                .where(InterfaceRow.device_id == device_id)
                .order_by(InterfaceRow.if_index)
            )
            for row in rows:
                smp = latest.get(row.if_index)
                out.append(
                    {
                        "if_index": row.if_index,
                        "name": row.name,
                        "alias": row.alias,
                        "speed_bps": row.speed_bps,
                        "status": row.status,
                        "status_since": _aware(row.status_since),
                        "in_bps": smp.in_bps if smp else None,
                        "out_bps": smp.out_bps if smp else None,
                        "in_err": smp.in_err if smp else None,
                        "out_err": smp.out_err if smp else None,
                        "in_disc": smp.in_disc if smp else None,
                        "out_disc": smp.out_disc if smp else None,
                    }
                )
            return out

    def changes(
        self, device_id: int, if_indexes: list[int] | None, start: datetime, end: datetime
    ) -> list[dict]:
        stmt = select(InterfaceChangeRow).where(
            InterfaceChangeRow.device_id == device_id,
            InterfaceChangeRow.ts >= _naive_utc(start),
            InterfaceChangeRow.ts <= _naive_utc(end),
        )
        if if_indexes is not None:
            stmt = stmt.where(InterfaceChangeRow.if_index.in_(if_indexes))
        stmt = stmt.order_by(InterfaceChangeRow.ts.desc(), InterfaceChangeRow.id.desc())
        with self._sf() as s:
            return [
                {
                    "if_index": r.if_index,
                    "name": r.name,
                    "ts": _aware(r.ts),
                    "from_status": r.from_status,
                    "to_status": r.to_status,
                    "duration_prev_s": r.duration_prev_s,
                    "note": r.note,
                }
                for r in s.scalars(stmt)
            ]

    def iter_samples(
        self,
        device_id: int,
        if_indexes: list[int] | None,
        start: datetime,
        end: datetime,
        chunk: int = 5000,
    ) -> Iterator[dict]:
        """Samples oldest first, read `chunk` rows at a time (keyset on (ts, id)) so an export
        never holds the whole range in memory."""
        lo, hi = _naive_utc(start), _naive_utc(end)
        last_id = 0
        last_ts: datetime | None = None
        while True:
            stmt = select(InterfaceSampleRow).where(
                InterfaceSampleRow.device_id == device_id,
                # Starts at the last row read, so SQLite does not rescan the window every page.
                InterfaceSampleRow.ts >= (last_ts or lo),
                InterfaceSampleRow.ts <= hi,
            )
            if if_indexes is not None:
                stmt = stmt.where(InterfaceSampleRow.if_index.in_(if_indexes))
            if last_ts is not None:
                stmt = stmt.where(
                    (InterfaceSampleRow.ts > last_ts)
                    | ((InterfaceSampleRow.ts == last_ts) & (InterfaceSampleRow.id > last_id))
                )
            stmt = stmt.order_by(InterfaceSampleRow.ts, InterfaceSampleRow.id).limit(chunk)
            with self._sf() as s:
                batch = list(s.scalars(stmt))
            for r in batch:
                yield {f: (_aware(r.ts) if f == "ts" else getattr(r, f)) for f in _SAMPLE_FIELDS}
            if len(batch) < chunk:
                return
            last_ts, last_id = batch[-1].ts, batch[-1].id

    def prune(self, changes_before: datetime, samples_before: datetime) -> None:
        with self._sf() as s:
            s.execute(
                delete(InterfaceChangeRow).where(InterfaceChangeRow.ts < _naive_utc(changes_before))
            )
            s.execute(
                delete(InterfaceSampleRow).where(InterfaceSampleRow.ts < _naive_utc(samples_before))
            )
            s.commit()
