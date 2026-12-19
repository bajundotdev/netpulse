"""Read a vendor's Atlassian Statuspage summary and turn it into a verdict.

Pure functions only: fetching the JSON is the checker's job.
"""

import html
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

NAME_MAX = 200
UPDATE_MAX = 500
MAX_NOTICES = 5
MAX_WHOLE_PARTS = 10
MAX_REASON_PARTS = 3

_INDICATOR_LEVEL = {
    "none": "up",
    "maintenance": "up",
    "minor": "degraded",
    "major": "degraded",
    "critical": "down",
}
_PART_LEVEL = {
    "operational": "up",
    "under_maintenance": "up",
    "degraded_performance": "degraded",
    "partial_outage": "degraded",
    "major_outage": "down",
}
_CURRENT_MAINTENANCE = ("in_progress", "verifying")
_TAG = re.compile(r"<[^>]*>")

Level = Literal["up", "degraded", "down"]


class NotAStatusPage(ValueError):
    pass


@dataclass(frozen=True)
class Part:
    id: str
    name: str
    group: str | None
    status: str


@dataclass(frozen=True)
class Notice:
    name: str
    status: str
    update: str | None
    updated_at: str | None
    url: str | None
    part_ids: frozenset[str]


@dataclass(frozen=True)
class StatusPage:
    name: str
    indicator: str
    description: str
    parts: tuple[Part, ...]
    incidents: tuple[Notice, ...]
    maintenances: tuple[Notice, ...]


@dataclass(frozen=True)
class Verdict:
    level: Level
    reason: str | None
    value: dict[str, Any]


def page_base(url: str) -> str:
    """Reduce any address on the site (a path, the JSON address) to scheme://host[:port]."""
    text = url.strip()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    return f"{parts.scheme}://{parts.netloc}"


def _clean(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    # Strip tags first, then unescape, so an escaped "&lt;img&gt;" ends up as plain text.
    text = html.unescape(_TAG.sub("", value))
    return text.strip()[:limit]


def _safe_url(value: Any) -> str | None:
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")):
        return value
    return None


def _entries(doc: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    items = doc.get(key)
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, Mapping)]


def _parse_parts(doc: Mapping[str, Any]) -> tuple[Part, ...]:
    entries = _entries(doc, "components")
    group_names = {
        str(e["id"]): _clean(e.get("name"), NAME_MAX)
        for e in entries
        if e.get("group") is True and e.get("id") is not None
    }
    parts = []
    for e in entries:
        if e.get("group") is True or e.get("id") is None:
            continue
        name = _clean(e.get("name"), NAME_MAX)
        if not name:
            continue
        group_id = e.get("group_id")
        group = group_names.get(str(group_id)) if group_id is not None else None
        status = e.get("status")
        parts.append(
            Part(
                id=str(e["id"]),
                name=name,
                group=group or None,
                status=status if isinstance(status, str) and status else "unknown",
            )
        )
    return tuple(parts)


def _parse_notices(doc: Mapping[str, Any], key: str) -> tuple[Notice, ...]:
    notices = []
    for e in _entries(doc, key):
        name = _clean(e.get("name"), NAME_MAX)
        if not name:
            continue
        updates = e.get("incident_updates")
        latest = updates[0] if isinstance(updates, list) and updates else None
        body = _clean(latest.get("body"), UPDATE_MAX) if isinstance(latest, Mapping) else ""
        updated_at = e.get("updated_at")
        status = e.get("status")
        comps = e.get("components")
        ids = (
            frozenset(str(c["id"]) for c in comps if isinstance(c, Mapping) and "id" in c)
            if isinstance(comps, list)
            else frozenset()
        )
        notices.append(
            Notice(
                name=name,
                status=status if isinstance(status, str) else "",
                update=body or None,
                updated_at=updated_at if isinstance(updated_at, str) else None,
                url=_safe_url(e.get("shortlink")),
                part_ids=ids,
            )
        )
    return tuple(notices)


def parse_summary(doc: Any) -> StatusPage:
    if not isinstance(doc, Mapping):
        raise NotAStatusPage("not a JSON object")
    page = doc.get("page")
    status = doc.get("status")
    if not isinstance(page, Mapping) or not isinstance(page.get("name"), str):
        raise NotAStatusPage("no page name")
    if not isinstance(status, Mapping) or not isinstance(status.get("indicator"), str):
        raise NotAStatusPage("no status indicator")
    return StatusPage(
        name=_clean(page["name"], NAME_MAX),
        indicator=status["indicator"],
        description=_clean(status.get("description"), NAME_MAX),
        parts=_parse_parts(doc),
        incidents=_parse_notices(doc, "incidents"),
        maintenances=tuple(
            n
            for n in _parse_notices(doc, "scheduled_maintenances")
            if n.status in _CURRENT_MAINTENANCE
        ),
    )


def _notice_dict(n: Notice) -> dict[str, Any]:
    return {
        "name": n.name,
        "status": n.status,
        "update": n.update,
        "updated_at": n.updated_at,
        "url": n.url,
    }


def _word(status: str) -> str:
    return status.replace("_", " ")


def _part_level(status: str) -> Level:
    return _PART_LEVEL.get(status, "degraded")  # type: ignore[return-value]


def decide(page: StatusPage, picked: Sequence[Mapping[str, str]] = ()) -> Verdict:
    chosen_ids = {p["id"] for p in picked}
    by_id = {p.id: p for p in page.parts}
    name_count = Counter(p.name for p in page.parts)

    def label(p: Part) -> str:
        # Zoom and Duo repeat part names across groups: show the group only where it tells apart.
        return f"{p.name} ({p.group})" if p.group and name_count[p.name] > 1 else p.name

    def touches(n: Notice) -> bool:
        # A notice that names no parts may be about everything, so it stays.
        return not chosen_ids or not n.part_ids or bool(n.part_ids & chosen_ids)

    incidents = [n for n in page.incidents if touches(n)]
    maintenances = [n for n in page.maintenances if touches(n)]

    if picked:
        level: Level = "up"
        shown: list[dict[str, str]] = []
        failing: list[tuple[int, int, str]] = []  # (worst first, page order, text)
        order = {p.id: i for i, p in enumerate(page.parts)}
        for i, want in enumerate(picked):
            found = by_id.get(want["id"])
            if found is None:
                # "missing" is our own word for a chosen part the page no longer lists.
                shown.append({"id": want["id"], "name": want["name"], "status": "missing"})
                failing.append((1, len(order) + i, f"{want['name']} is no longer listed"))
                part_level: Level = "degraded"
            else:
                shown.append({"id": found.id, "name": label(found), "status": found.status})
                part_level = _part_level(found.status)
                if part_level != "up":
                    rank = 0 if found.status == "major_outage" else 1
                    failing.append(
                        (rank, order[found.id], f"{label(found)} {_word(found.status)}")
                    )
            if part_level == "down" or (part_level == "degraded" and level == "up"):
                level = part_level
        failing.sort(key=lambda f: f[:2])
        texts = [f[2] for f in failing]
        reason = None
        if texts:
            reason = ", ".join(texts[:MAX_REASON_PARTS])
            if len(texts) > MAX_REASON_PARTS:
                reason += f", +{len(texts) - MAX_REASON_PARTS} more"
            if incidents:
                reason += f" – {incidents[0].name}"
        more = 0
    else:
        level = _INDICATOR_LEVEL.get(page.indicator, "degraded")  # type: ignore[assignment]
        reason = None
        if level != "up":
            reason = page.description or page.indicator
            if incidents:
                reason += f" – {incidents[0].name}"
        broken = [p for p in page.parts if p.status != "operational"]
        shown = [
            {"id": p.id, "name": label(p), "status": p.status} for p in broken[:MAX_WHOLE_PARTS]
        ]
        more = max(0, len(broken) - MAX_WHOLE_PARTS)

    return Verdict(
        level=level,
        reason=reason,
        value={
            "reachable": True,
            "page_name": page.name,
            "description": page.description,
            "parts": shown,
            "more_parts": more,
            "incidents": [_notice_dict(n) for n in incidents[:MAX_NOTICES]],
            "maintenances": [_notice_dict(n) for n in maintenances[:MAX_NOTICES]],
        },
    )
