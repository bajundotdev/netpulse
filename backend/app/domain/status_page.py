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
WORD_MAX = 50  # status words, indicator, updated_at
LINK_MAX = 500
ID_MAX = 100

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
# A tag starts with "<" and a letter and holds no "<" or ">": linear on any input.
_TAG = re.compile(r"</?([A-Za-z][^<>]*)>")
_NAME = re.compile(r"[A-Za-z0-9]+")
_INLINE_TAGS = frozenset({"b", "i", "em", "strong", "a", "span", "code"})
_BLANKS = re.compile(r"[\s\x00-\x1f\x7f]+")
_DROPPED_INCIDENT = ("resolved", "postmortem")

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


def _tag_gap(match: re.Match[str]) -> str:
    # <b>Login</b>, API stays "Login, API"; <p>One.</p><p>Two.</p> does not run together.
    name = _NAME.match(match.group(1))
    return "" if name and name.group().lower() in _INLINE_TAGS else " "


def _clean(value: Any, limit: int) -> str:
    """The one door for vendor text: no tags, no control characters, no lone surrogates, capped."""
    if not isinstance(value, str):
        return ""
    # Strip tags first, then unescape, so an escaped "&lt;img&gt;" ends up as plain text.
    text = html.unescape(_TAG.sub(_tag_gap, value))
    # After unescape: "&#xD83D;" must not bring a lone surrogate back.
    text = text.encode("utf-8", "replace").decode("utf-8")
    return _BLANKS.sub(" ", text).strip()[:limit]


def _id(value: Any) -> str | None:
    """A part, group or notice-part id as clean text; None when absent, empty or too long."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = _clean(str(value), ID_MAX + 1)
    return text if text and len(text) <= ID_MAX else None


def _safe_url(value: Any) -> str | None:
    text = _clean(value, LINK_MAX + 1)  # a cut link is a wrong link: too long is dropped
    if len(text) <= LINK_MAX and text.lower().startswith(("http://", "https://")):
        return text
    return None


def _entries(doc: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    items = doc.get(key)
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, Mapping)]


def _parse_parts(doc: Mapping[str, Any]) -> tuple[Part, ...]:
    entries = _entries(doc, "components")
    group_names = {
        gid: _clean(e.get("name"), NAME_MAX)
        for e in entries
        if e.get("group") is True and (gid := _id(e.get("id"))) is not None
    }
    parts = []
    for e in entries:
        pid = _id(e.get("id"))
        if e.get("group") is True or pid is None:
            continue
        name = _clean(e.get("name"), NAME_MAX)
        if not name:
            continue
        group_id = _id(e.get("group_id"))
        group = group_names.get(group_id) if group_id is not None else None
        parts.append(
            Part(
                id=pid,
                name=name,
                group=group or None,
                status=_clean(e.get("status"), WORD_MAX) or "unknown",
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
        comps = e.get("components")
        ids = (
            frozenset(
                i for c in comps if isinstance(c, Mapping) and (i := _id(c.get("id"))) is not None
            )
            if isinstance(comps, list)
            else frozenset()
        )
        notices.append(
            Notice(
                name=name,
                status=_clean(e.get("status"), WORD_MAX),
                update=body or None,
                updated_at=_clean(e.get("updated_at"), WORD_MAX) or None,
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
        indicator=_clean(status["indicator"], WORD_MAX),
        description=_clean(status.get("description"), NAME_MAX),
        parts=_parse_parts(doc),
        incidents=tuple(
            n for n in _parse_notices(doc, "incidents") if n.status not in _DROPPED_INCIDENT
        ),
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
        part_maintenance = False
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
                part_maintenance = part_maintenance or found.status == "under_maintenance"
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
        maintenance = part_maintenance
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
        maintenance = page.indicator == "maintenance"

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
            "maintenance": bool(maintenances) or maintenance,
        },
    )
