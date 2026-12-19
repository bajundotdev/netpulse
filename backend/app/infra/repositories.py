from datetime import UTC, datetime

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, sessionmaker

from app.domain.history import Transition
from app.domain.models import CheckConfig, CheckType, DeviceConfig, DomainEvent, SnmpSettings
from app.infra.crypto import SecretBox
from app.infra.db import CheckRow, DeviceRow, EventRow, StatusHistoryRow


class DuplicateNameError(Exception):
    pass


class NotFoundError(Exception):
    pass


# plain API field -> encrypted column
_SECRET_FIELDS = {
    "snmp_community": "snmp_community_enc",
    "snmp_auth_key": "snmp_auth_key_enc",
    "snmp_priv_key": "snmp_priv_key_enc",
}


class DeviceRepository:
    def __init__(self, session_factory: sessionmaker, box: SecretBox):
        self._sf = session_factory
        self._box = box

    def list(self) -> list[DeviceRow]:
        with self._sf() as s:
            return list(s.scalars(select(DeviceRow).order_by(DeviceRow.id)))

    def get(self, id: int) -> DeviceRow:
        with self._sf() as s:
            row = s.get(DeviceRow, id)
            if row is None:
                raise NotFoundError(f"device {id}")
            return row

    def create(self, data: dict) -> DeviceRow:
        row = DeviceRow()
        self._apply(row, data)
        with self._sf() as s:
            s.add(row)
            self._commit(s)
            return row

    def update(self, id: int, data: dict) -> DeviceRow:
        with self._sf() as s:
            row = s.get(DeviceRow, id)
            if row is None:
                raise NotFoundError(f"device {id}")
            self._apply(row, data)
            self._commit(s)
            return row

    def delete(self, id: int) -> None:
        with self._sf() as s:
            row = s.get(DeviceRow, id)
            if row is None:
                raise NotFoundError(f"device {id}")
            s.delete(row)
            s.commit()

    def secret_flags(self, row: DeviceRow) -> dict[str, bool]:
        """has_* flags from successful decryption: an unreadable secret counts as missing."""
        return {
            "has_community": self._box.decrypt(row.snmp_community_enc) is not None,
            "has_auth_key": self._box.decrypt(row.snmp_auth_key_enc) is not None,
            "has_priv_key": self._box.decrypt(row.snmp_priv_key_enc) is not None,
        }

    def to_config(self, row: DeviceRow) -> DeviceConfig:
        snmp = None
        if row.snmp_version is not None:
            snmp = SnmpSettings(
                version=row.snmp_version,
                port=row.snmp_port,
                community=self._box.decrypt(row.snmp_community_enc),
                user=row.snmp_user,
                auth_proto=row.snmp_auth_proto,
                auth_key=self._box.decrypt(row.snmp_auth_key_enc),
                priv_proto=row.snmp_priv_proto,
                priv_key=self._box.decrypt(row.snmp_priv_key_enc),
            )
        with self._sf() as s:
            check_rows = s.scalars(
                select(CheckRow).where(CheckRow.device_id == row.id).order_by(CheckRow.id)
            )
            checks = tuple(
                CheckConfig(
                    c.id,
                    CheckType(c.type),
                    dict(c.params or {}),
                    c.enabled,
                    secret=self._box.decrypt(c.secret_enc),
                )
                for c in check_rows
            )
        return DeviceConfig(
            id=row.id,
            name=row.name,
            host=row.host,
            kind=row.kind,
            enabled=row.enabled,
            interval_s=row.interval_s,
            fail_threshold=row.fail_threshold,
            timeout_ms=row.timeout_ms,
            liveness=row.liveness,
            liveness_port=row.liveness_port,
            url=row.url,
            snmp=snmp,
            checks=checks,
            status_parts=tuple(dict(p) for p in row.status_parts or ()),
        )

    def _apply(self, row: DeviceRow, data: dict) -> None:
        columns = set(DeviceRow.__table__.columns.keys()) - {"id", "created_at", "updated_at"}
        for key, value in data.items():
            if key in _SECRET_FIELDS:
                if value is None:
                    continue  # keep
                setattr(row, _SECRET_FIELDS[key], None if value == "" else self._box.encrypt(value))
            elif key in columns and key not in _SECRET_FIELDS.values():
                setattr(row, key, value)

    @staticmethod
    def _commit(s) -> None:
        try:
            s.commit()
        except IntegrityError as exc:
            s.rollback()
            raise DuplicateNameError("device name already exists") from exc


def _auth_wanted(type: str, params: dict) -> bool:
    return type == "http" and bool(params.get("auth"))


class CheckRepository:
    """Checks. The write-only `secret` is encrypted into `secret_enc` and only ever read back
    decrypted by DeviceRepository.to_config (for the checker) or as a has_secret flag."""

    def __init__(self, session_factory: sessionmaker, box: SecretBox):
        self._sf = session_factory
        self._box = box

    def has_secret(self, row: CheckRow) -> bool:
        return self._box.decrypt(row.secret_enc) is not None

    def list_for_device(self, device_id: int) -> list[CheckRow]:
        with self._sf() as s:
            return list(
                s.scalars(
                    select(CheckRow).where(CheckRow.device_id == device_id).order_by(CheckRow.id)
                )
            )

    def get(self, id: int) -> CheckRow:
        with self._sf() as s:
            row = s.get(CheckRow, id)
            if row is None:
                raise NotFoundError(f"check {id}")
            return row

    def create(self, device_id: int, data: dict) -> CheckRow:
        with self._sf() as s:
            if s.get(DeviceRow, device_id) is None:
                raise NotFoundError(f"device {device_id}")
            row = CheckRow(
                device_id=device_id,
                type=str(data["type"]),
                params=data.get("params") or {},
                enabled=data.get("enabled", True),
            )
            secret = data.get("secret")
            row.secret_enc = self._box.encrypt(secret) if secret else None
            if not _auth_wanted(row.type, row.params):
                row.secret_enc = None
            s.add(row)
            s.commit()
            return row

    def update(self, id: int, data: dict) -> CheckRow:
        with self._sf() as s:
            row = s.get(CheckRow, id)
            if row is None:
                raise NotFoundError(f"check {id}")
            if "type" in data:
                row.type = str(data["type"])
            if "params" in data:
                row.params = data["params"] or {}
            if "enabled" in data:
                row.enabled = data["enabled"]
            secret = data.get("secret")
            if secret is not None:  # None keeps the stored secret, "" clears it
                row.secret_enc = self._box.encrypt(secret) if secret else None
            if not _auth_wanted(row.type, row.params or {}):
                row.secret_enc = None  # another type, or no auth any more: nothing to keep
            s.commit()
            return row

    def delete(self, id: int) -> None:
        with self._sf() as s:
            row = s.get(CheckRow, id)
            if row is None:
                raise NotFoundError(f"check {id}")
            s.delete(row)
            s.commit()


class EventRepository:
    def __init__(self, session_factory: sessionmaker):
        self._sf = session_factory

    def add(self, ev: DomainEvent) -> dict:
        row = EventRow(
            ts=ev.ts.astimezone(UTC).replace(tzinfo=None),
            device_id=ev.device_id,
            check_id=ev.check_id,
            severity=str(ev.severity),
            kind=str(ev.kind),
            message=ev.message,
            status=ev.status,
            previous_status=ev.previous_status,
            # Info events (a device coming UP, a pause) need no attention, so they start acknowledged.
            acknowledged=str(ev.severity) == "info",
        )
        with self._sf() as s:
            s.add(row)
            s.commit()
            return self._to_dict(row)

    # Defined before list(), whose name shadows the builtin in annotations below it.
    def page(self, start: datetime, end: datetime, after_id: int, limit: int) -> list[dict]:
        """Events in [start, end) with id > after_id, by id: one short session per chunk."""
        stmt = (
            select(EventRow)
            .where(EventRow.ts >= _naive_utc(start), EventRow.ts < _naive_utc(end), EventRow.id > after_id)
            .order_by(EventRow.id)
            .limit(limit)
        )
        with self._sf() as s:
            return [
                {
                    "id": r.id,
                    "ts": r.ts.replace(tzinfo=UTC),
                    "device_id": r.device_id,
                    "severity": r.severity,
                    "kind": r.kind,
                    "message": r.message,
                    "status": r.status,
                    "previous_status": r.previous_status,
                    "acknowledged": r.acknowledged,
                }
                for r in s.scalars(stmt)
            ]

    def list(
        self,
        device_id: int | None = None,
        severity: str | None = None,
        limit: int = 100,
        before_id: int | None = None,
    ) -> list[dict]:
        stmt = select(EventRow)
        if device_id is not None:
            stmt = stmt.where(EventRow.device_id == device_id)
        if severity is not None:
            stmt = stmt.where(EventRow.severity == str(severity))
        if before_id is not None:
            stmt = stmt.where(EventRow.id < before_id)
        stmt = stmt.order_by(EventRow.id.desc()).limit(limit)
        with self._sf() as s:
            return [self._to_dict(r) for r in s.scalars(stmt)]

    def ack(self, id: int) -> None:
        with self._sf() as s:
            row = s.get(EventRow, id)
            if row is None:
                raise NotFoundError(f"event {id}")
            row.acknowledged = True
            s.commit()

    def clear(self) -> int:
        with self._sf() as s:
            result = s.execute(delete(EventRow))
            s.commit()
            return result.rowcount

    @staticmethod
    def _to_dict(row: EventRow) -> dict:
        return {
            "id": row.id,
            "ts": row.ts.replace(tzinfo=UTC).isoformat(),
            "device_id": row.device_id,
            "check_id": row.check_id,
            "severity": row.severity,
            "kind": row.kind,
            "message": row.message,
            "status": row.status,
            "previous_status": row.previous_status,
            "acknowledged": row.acknowledged,
        }


def _naive_utc(ts: datetime) -> datetime:
    return ts.astimezone(UTC).replace(tzinfo=None)


class StatusHistoryRepository:
    """Every device status change; timestamps are stored naive UTC and returned aware UTC."""

    def __init__(self, session_factory: sessionmaker):
        self._sf = session_factory

    def add(self, device_id: int, status: str, ts: datetime) -> None:
        self.add_many([device_id], status, ts)

    def add_many(self, device_ids: list[int], status: str, ts: datetime) -> None:
        if not device_ids:
            return
        naive = _naive_utc(ts)
        with self._sf() as s:
            # A device deleted meanwhile has no history to extend.
            known = s.scalars(select(DeviceRow.id).where(DeviceRow.id.in_(set(device_ids))))
            s.add_all(StatusHistoryRow(device_id=i, status=status, ts=naive) for i in sorted(known))
            s.commit()

    def last_known_statuses(self) -> dict[int, str]:
        """Each device's newest real status (UP, DEGRADED, DOWN or PAUSED), ignoring the
        STOPPED and UNKNOWN rows a shutdown and restart write."""
        real = ("UP", "DEGRADED", "DOWN", "PAUSED")
        ranked = (
            select(
                StatusHistoryRow.device_id,
                StatusHistoryRow.status,
                func.row_number()
                .over(
                    partition_by=StatusHistoryRow.device_id,
                    order_by=(StatusHistoryRow.ts.desc(), StatusHistoryRow.id.desc()),
                )
                .label("rn"),
            )
            .where(StatusHistoryRow.status.in_(real))
            .subquery()
        )
        with self._sf() as s:
            rows = s.execute(select(ranked.c.device_id, ranked.c.status).where(ranked.c.rn == 1))
            return {device_id: status for device_id, status in rows}

    def page(
        self,
        start: datetime,
        end: datetime,
        after: tuple[int, datetime, int] | None,
        limit: int,
    ) -> list[dict]:
        """Rows in [start, end) by (device_id, ts, id), strictly after the `after` key."""
        stmt = select(StatusHistoryRow).where(
            StatusHistoryRow.ts >= _naive_utc(start), StatusHistoryRow.ts < _naive_utc(end)
        )
        if after is not None:
            device_id, ts, id = after
            stmt = stmt.where(
                tuple_(StatusHistoryRow.device_id, StatusHistoryRow.ts, StatusHistoryRow.id)
                > tuple_(device_id, _naive_utc(ts), id)
            )
        stmt = stmt.order_by(StatusHistoryRow.device_id, StatusHistoryRow.ts, StatusHistoryRow.id).limit(limit)
        with self._sf() as s:
            return [
                {"id": r.id, "device_id": r.device_id, "ts": r.ts.replace(tzinfo=UTC), "status": r.status}
                for r in s.scalars(stmt)
            ]

    def window_rows(self, start: datetime, end: datetime) -> dict[int, list[Transition]]:
        """Per device, rows in [start, end] by (ts, id), plus its newest row before start."""
        lo, hi = _naive_utc(start), _naive_utc(end)
        before_start = self._newest_before_ids(lo)
        stmt = (
            select(StatusHistoryRow)
            .where(
                StatusHistoryRow.ts <= hi,
                (StatusHistoryRow.ts >= lo) | StatusHistoryRow.id.in_(before_start),
            )
            .order_by(StatusHistoryRow.ts, StatusHistoryRow.id)
        )
        out: dict[int, list[Transition]] = {}
        with self._sf() as s:
            for r in s.scalars(stmt):
                out.setdefault(r.device_id, []).append((r.ts.replace(tzinfo=UTC), r.status))
        return out

    @staticmethod
    def _newest_before_ids(lo: datetime):
        """Id of each device's newest row before `lo`, via the (device_id, ts) index."""
        prev = aliased(StatusHistoryRow)
        newest_ts = (
            select(prev.id)
            .where(prev.device_id == DeviceRow.id, prev.ts < lo)
            .order_by(prev.ts.desc(), prev.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        return select(newest_ts).select_from(DeviceRow).where(newest_ts.is_not(None))

    def problem_entries_since(self, since: datetime) -> int:
        """Rows since `since` that enter DOWN/DEGRADED from a different (or no) previous status."""
        lo = _naive_utc(since)
        # Only rows in the window plus each device's newest earlier row (the "previous").
        relevant = select(StatusHistoryRow.id).where(
            (StatusHistoryRow.ts >= lo) | StatusHistoryRow.id.in_(self._newest_before_ids(lo))
        )
        ranked = (
            select(
                StatusHistoryRow.ts.label("ts"),
                StatusHistoryRow.status.label("status"),
                func.lag(StatusHistoryRow.status)
                .over(
                    partition_by=StatusHistoryRow.device_id,
                    order_by=(StatusHistoryRow.ts, StatusHistoryRow.id),
                )
                .label("prev"),
            )
            .where(StatusHistoryRow.id.in_(relevant))
            .subquery()
        )
        stmt = (
            select(func.count())
            .select_from(ranked)
            .where(
                ranked.c.ts >= lo,
                ranked.c.status.in_(("DOWN", "DEGRADED")),
                (ranked.c.prev.is_(None)) | (ranked.c.prev != ranked.c.status),
            )
        )
        with self._sf() as s:
            return s.scalar(stmt) or 0

    def prune(self, cutoff: datetime) -> int:
        """Delete rows older than cutoff, keeping each device's newest such row."""
        naive = _naive_utc(cutoff)
        newest_old = (
            select(func.max(StatusHistoryRow.id))
            .where(StatusHistoryRow.ts < naive)
            .group_by(StatusHistoryRow.device_id)
        )
        stmt = delete(StatusHistoryRow).where(
            StatusHistoryRow.ts < naive, StatusHistoryRow.id.not_in(newest_old)
        )
        with self._sf() as s:
            result = s.execute(stmt)
            s.commit()
            return result.rowcount
