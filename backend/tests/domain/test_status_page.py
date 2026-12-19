import pytest

from app.domain.status_page import (
    NotAStatusPage,
    decide,
    page_base,
    parse_summary,
)


def part(id_, name, status="operational", **extra):
    return {"id": id_, "name": name, "status": status, "position": 1, **extra}


def notice(name, comps=(), status="investigating", **extra):
    return {
        "id": "n-" + name,
        "name": name,
        "status": status,
        "impact": "minor",
        "updated_at": "2026-12-19T01:00:00Z",
        "shortlink": "https://stspg.io/abc",
        "incident_updates": [{"body": "Looking into it", "status": status}],
        "components": [{"id": c, "name": c} for c in comps],
        **extra,
    }


def summary(**overrides):
    doc = {
        "page": {"id": "p1", "name": "Example", "url": "https://x.test"},
        "status": {"indicator": "none", "description": "All Systems Operational"},
        "components": [
            part("a", "Actions"),
            part("b", "Pages"),
        ],
        "incidents": [],
        "scheduled_maintenances": [],
    }
    doc.update(overrides)
    return doc


ACTIONS = {"id": "a", "name": "Actions"}
PAGES = {"id": "b", "name": "Pages"}


@pytest.mark.parametrize(
    "url",
    [
        "https://www.githubstatus.com/",
        "https://www.githubstatus.com/history?x=1",
        "https://www.githubstatus.com/api/v2/summary.json",
        "https://www.githubstatus.com",
    ],
)
def test_page_base(url):
    assert page_base(url) == "https://www.githubstatus.com"


def test_page_base_keeps_port():
    assert page_base("http://status.test:8080/api/v2/summary.json") == "http://status.test:8080"


@pytest.mark.parametrize(
    "indicator,level",
    [
        ("none", "up"),
        ("maintenance", "up"),
        ("minor", "degraded"),
        ("major", "degraded"),
        ("critical", "down"),
        ("weird", "degraded"),
    ],
)
def test_indicator_mapping(indicator, level):
    page = parse_summary(summary(status={"indicator": indicator, "description": "D"}))
    assert decide(page).level == level


@pytest.mark.parametrize(
    "status,level",
    [
        ("operational", "up"),
        ("under_maintenance", "up"),
        ("degraded_performance", "degraded"),
        ("partial_outage", "degraded"),
        ("major_outage", "down"),
        ("something_new", "degraded"),
    ],
)
def test_part_mapping(status, level):
    doc = summary(
        status={"indicator": "critical", "description": "bad"},
        components=[part("a", "Actions", status)],
    )
    assert decide(parse_summary(doc), [ACTIONS]).level == level


def test_worst_chosen_part_wins():
    doc = summary(components=[part("a", "Actions", "major_outage"), part("b", "Pages")])
    verdict = decide(parse_summary(doc), [ACTIONS, PAGES])
    assert verdict.level == "down"
    assert verdict.reason == "Actions major outage"


def test_unchosen_parts_do_not_matter():
    doc = summary(components=[part("a", "Actions"), part("b", "Pages", "major_outage")])
    verdict = decide(parse_summary(doc), [ACTIONS])
    assert verdict.level == "up"
    assert verdict.reason is None


def test_chosen_part_missing_from_page():
    doc = summary(components=[part("b", "Pages")])
    verdict = decide(parse_summary(doc), [ACTIONS])
    assert verdict.level == "degraded"
    assert verdict.reason == "Actions is no longer listed"


def test_reason_names_the_incident():
    doc = summary(
        status={"indicator": "minor", "description": "Partially Degraded Service"},
        incidents=[notice("WARP geolocation", ["a"])],
    )
    verdict = decide(parse_summary(doc))
    assert verdict.level == "degraded"
    assert verdict.reason == "Partially Degraded Service – WARP geolocation"


def test_reason_uses_indicator_when_description_is_empty():
    doc = summary(status={"indicator": "minor", "description": ""})
    assert decide(parse_summary(doc)).reason == "minor"


def test_reason_lists_three_parts_then_counts():
    parts = [part(str(i), f"P{i}", "degraded_performance") for i in range(5)]
    picked = [{"id": str(i), "name": f"P{i}"} for i in range(5)]
    verdict = decide(parse_summary(summary(components=parts)), picked)
    assert verdict.reason == (
        "P0 degraded performance, P1 degraded performance, P2 degraded performance, +2 more"
    )


def test_reason_lists_worst_parts_first():
    doc = summary(components=[part("a", "Actions", "partial_outage"),
                             part("b", "Pages", "major_outage")])
    verdict = decide(parse_summary(doc), [ACTIONS, PAGES])
    assert verdict.reason == "Pages major outage, Actions partial outage"


def test_chosen_reason_names_incident_touching_chosen_parts():
    doc = summary(
        components=[part("a", "Actions", "partial_outage"), part("b", "Pages")],
        incidents=[notice("Other thing", ["b"]), notice("Runner delays", ["a"])],
    )
    verdict = decide(parse_summary(doc), [ACTIONS])
    assert verdict.reason == "Actions partial outage – Runner delays"


def test_incidents_and_maintenance_filtered_to_chosen_parts():
    doc = summary(
        incidents=[notice("Mine", ["a"]), notice("Theirs", ["b"]), notice("Everything")],
        scheduled_maintenances=[
            notice("Mine m", ["a"], "in_progress"),
            notice("Theirs m", ["b"], "in_progress"),
        ],
    )
    value = decide(parse_summary(doc), [ACTIONS]).value
    assert [i["name"] for i in value["incidents"]] == ["Mine", "Everything"]
    assert [m["name"] for m in value["maintenances"]] == ["Mine m"]
    whole = decide(parse_summary(doc)).value
    assert [i["name"] for i in whole["incidents"]] == ["Mine", "Theirs", "Everything"]


def test_scheduled_maintenance_is_not_current():
    doc = summary(
        status={"indicator": "maintenance", "description": "Under Maintenance"},
        scheduled_maintenances=[
            notice("Later", [], "scheduled"),
            notice("Now", [], "in_progress"),
            notice("Checking", [], "verifying"),
            notice("Done", [], "completed"),
        ],
    )
    verdict = decide(parse_summary(doc))
    assert verdict.level == "up"
    assert [m["name"] for m in verdict.value["maintenances"]] == ["Now", "Checking"]


def test_missing_incident_and_group_keys():
    doc = {
        "page": {"name": "OpenAI"},
        "status": {"indicator": "none", "description": "All good"},
        "components": [{"id": "x", "name": "API", "status": "operational"}],
    }
    page = parse_summary(doc)
    assert page.incidents == () and page.maintenances == ()
    assert page.parts[0].group is None
    assert decide(page).value["incidents"] == []


def test_groups_are_not_parts():
    doc = summary(
        components=[
            part("g", "Zoom Meetings", group=True),
            part("a", "Audio", group_id="g", group=False),
            part("b", "Video", group_id="g"),
            part("c", "Loose", group_id=None),
        ]
    )
    page = parse_summary(doc)
    assert [(p.name, p.group) for p in page.parts] == [
        ("Audio", "Zoom Meetings"),
        ("Video", "Zoom Meetings"),
        ("Loose", None),
    ]


def test_whole_service_lists_first_ten_parts_not_operational():
    parts = [part(str(i), f"P{i}", "partial_outage") for i in range(13)]
    parts.append(part("ok", "Fine"))
    verdict = decide(parse_summary(summary(components=parts)))
    assert len(verdict.value["parts"]) == 10
    assert verdict.value["more_parts"] == 3
    assert all(p["name"] != "Fine" for p in verdict.value["parts"])


def test_value_shape_for_chosen_parts():
    value = decide(parse_summary(summary()), [ACTIONS]).value
    assert value["reachable"] is True
    assert value["page_name"] == "Example"
    assert value["parts"] == [{"id": "a", "name": "Actions", "status": "operational"}]
    assert value["more_parts"] == 0


def test_notices_are_capped_at_five():
    doc = summary(incidents=[notice(f"I{i}") for i in range(8)])
    assert len(decide(parse_summary(doc)).value["incidents"]) == 5


def test_vendor_text_is_cleaned():
    bad = notice("<b>Down</b> &amp; out", ["a"])
    bad["incident_updates"] = [{"body": "<p>Fix &amp; <b>deploy</b></p>"}]
    long_ = notice("L" * 300, ["a"])
    long_["incident_updates"] = [{"body": "x" * 900}]
    long_["shortlink"] = "javascript:alert(1)"
    escaped = notice("E", ["a"])
    escaped["incident_updates"] = [{"body": "&lt;img src=x&gt;"}]
    page = parse_summary(summary(incidents=[bad, long_, escaped]))
    first, second, third = page.incidents
    assert first.name == "Down & out"
    assert first.update == "Fix & deploy"
    assert first.url == "https://stspg.io/abc"
    assert len(second.name) == 200
    assert len(second.update) == 500
    assert second.url is None
    assert third.update == "<img src=x>"


@pytest.mark.parametrize(
    "doc", [[], {}, {"status": "ok"}, "text", None, {"page": {}, "status": {}}]
)
def test_not_a_status_page(doc):
    with pytest.raises(NotAStatusPage):
        parse_summary(doc)


def test_malformed_entries_are_skipped():
    doc = summary(
        components=["junk", {"id": "a"}, part("b", "Pages")],
        incidents=[None, "x", notice("Real")],
        scheduled_maintenances=[5],
    )
    page = parse_summary(doc)
    assert [p.id for p in page.parts] == ["b"]
    assert [n.name for n in page.incidents] == ["Real"]


def repeated_names():
    return summary(
        components=[
            part("g1", "Zoom Meetings", group=True),
            part("g2", "Zoom Phone", group=True),
            part("a", "Audio", "major_outage", group_id="g1"),
            part("b", "Audio", "partial_outage", group_id="g2"),
            part("c", "Video", "degraded_performance", group_id="g1"),
        ]
    )


def test_repeated_part_names_carry_their_group_when_chosen():
    picked = [{"id": "a", "name": "Audio"}, {"id": "c", "name": "Video"}]
    verdict = decide(parse_summary(repeated_names()), picked)
    assert verdict.reason == "Audio (Zoom Meetings) major outage, Video degraded performance"
    assert [p["name"] for p in verdict.value["parts"]] == ["Audio (Zoom Meetings)", "Video"]


def test_repeated_part_names_carry_their_group_for_the_whole_service():
    verdict = decide(parse_summary(repeated_names()))
    assert [p["name"] for p in verdict.value["parts"]] == [
        "Audio (Zoom Meetings)",
        "Audio (Zoom Phone)",
        "Video",
    ]
