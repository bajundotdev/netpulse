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


# ---- hostile vendor text (final review fixes) ----

SURR = "\ud83d"


def encodes(text):
    text.encode("utf-8")  # raises on a lone surrogate
    return text


def hostile_doc():
    bad = f"Bad{SURR}"
    inc = notice(bad, [bad, "a"], status=bad)
    inc["incident_updates"] = [{"body": bad}]
    inc["updated_at"] = bad
    inc["shortlink"] = "https://stspg.io/" + SURR
    maint = notice(bad, [bad], status="in_progress")
    return summary(
        page={"name": bad},
        status={"indicator": "minor", "description": bad},
        components=[
            part(bad + "g", bad, group=True),
            part(bad, bad, bad, group_id=bad + "g"),
            part("a", "Actions"),
        ],
        incidents=[inc],
        scheduled_maintenances=[maint],
    )


def test_a_lone_surrogate_never_survives_in_any_string_field():
    page = parse_summary(hostile_doc())
    strings = [page.name, page.indicator, page.description]
    for p in page.parts:
        strings += [p.id, p.name, p.status, p.group or ""]
    for n in (*page.incidents, *page.maintenances):
        strings += [n.name, n.status, n.update or "", n.updated_at or "", n.url or ""]
        strings += list(n.part_ids)
    assert len(strings) > 15
    for s in strings:
        encodes(s)
    verdict = decide(page, [{"id": f"Bad{SURR}".replace(SURR, "?"), "name": "x"}])
    import json

    json.dumps(verdict.value, ensure_ascii=False).encode("utf-8")
    encodes(verdict.reason or "")


def test_a_surrogate_brought_back_by_an_entity_is_removed_too():
    doc = summary(incidents=[notice("Login &#xD83D; and &#55357; broken")])
    name = parse_summary(doc).incidents[0].name
    encodes(name)
    assert name.startswith("Login ") and name.endswith(" broken")


def test_group_and_notice_ids_are_cleaned_the_same_way_as_part_ids():
    doc = summary(
        components=[
            part(f"g{SURR}", "Grp", group=True),
            part(f"p{SURR}", "Audio", group_id=f"g{SURR}"),
        ],
        incidents=[notice("I", [f"p{SURR}"])],
    )
    page = parse_summary(doc)
    assert page.parts[0].group == "Grp"
    assert page.incidents[0].part_ids == page.incidents[0].part_ids & {page.parts[0].id}
    assert page.incidents[0].part_ids == {page.parts[0].id}


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("<p>First.</p><p>Second.</p>", "First. Second."),
        ("latency < 5 ms for A and errors > 3%", "latency < 5 ms for A and errors > 3%"),
        ("<b>Login</b>, API", "Login, API"),
        ("a<br>b", "a b"),
        ("x\x00y\x1bz\r\nw\t v", "x y z w v"),
        ("  &lt;img&gt;  ", "<img>"),
        ("Fix &amp; <b>deploy</b>", "Fix & deploy"),
        ("<a href='x'>link</a> here", "link here"),
    ],
)
def test_tags_and_whitespace(raw, clean):
    assert parse_summary(summary(incidents=[notice(raw)])).incidents[0].name == clean


def test_fields_are_capped():
    long_n = "n" * 300
    doc = summary(
        status={"indicator": "i" * 80, "description": "d"},
        components=[part("a", "Actions", "s" * 80), part("i" * 101, "Too long id"), part("", "No id")],
        incidents=[
            notice(
                "I",
                ["a"],
                status="t" * 80,
                updated_at="u" * 80,
                shortlink="https://x.test/" + "l" * 500,
            ),
            notice("J", ["a"], shortlink="https://x.test/" + "l" * 400),
        ],
    )
    page = parse_summary(doc)
    assert len(page.indicator) == 50
    assert [p.id for p in page.parts] == ["a"]
    assert len(page.parts[0].status) == 50
    first, second = page.incidents
    assert len(first.status) == 50 and len(first.updated_at) == 50
    assert first.url is None  # dropped, not cut
    assert second.url == "https://x.test/" + "l" * 400
    assert long_n


def test_numeric_ids_keep_working():
    doc = summary(
        components=[part(7, "Seven", group_id=3), part(3, "Grp", group=True)],
        incidents=[notice("I", [7])],
    )
    page = parse_summary(doc)
    assert page.parts[0].id == "7" and page.parts[0].group == "Grp"
    assert page.incidents[0].part_ids == {"7"}


def test_resolved_and_postmortem_incidents_are_dropped():
    doc = summary(
        incidents=[
            notice("A", status="resolved"),
            notice("B", status="postmortem"),
            notice("C", status="monitoring"),
        ]
    )
    assert [n.name for n in parse_summary(doc).incidents] == ["C"]


def test_maintenance_flag():
    quiet = decide(parse_summary(summary())).value
    assert quiet["maintenance"] is False
    notice_now = summary(scheduled_maintenances=[notice("M", [], "in_progress")])
    assert decide(parse_summary(notice_now)).value["maintenance"] is True
    flag = summary(status={"indicator": "maintenance", "description": "Under Maintenance"})
    assert decide(parse_summary(flag)).value["maintenance"] is True
    parts = [part("a", "Actions", "under_maintenance"), part("b", "Pages")]
    many = summary(components=parts)
    # one part of many does not make the whole service "under maintenance"
    assert decide(parse_summary(many)).value["maintenance"] is False
    assert decide(parse_summary(many), [ACTIONS]).value["maintenance"] is True
    assert decide(parse_summary(many), [PAGES]).value["maintenance"] is False


@pytest.mark.parametrize(
    "body",
    ["<" * 1_000_000, "<a" * 500_000, "&" * 1_000_000, " " * 1_000_000, "<a " + "x" * 1_000_000],
)
def test_huge_hostile_text_is_parsed_fast(body):
    import time

    doc = summary(incidents=[notice("I")], page={"name": body})
    doc["incidents"][0]["incident_updates"] = [{"body": body}]
    start = time.perf_counter()
    page = parse_summary(doc)
    assert time.perf_counter() - start < 2
    assert len(page.incidents[0].update or "") <= 500
