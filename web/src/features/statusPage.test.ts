import { describe, expect, test } from "vitest";
import type { LiveDevice, ResultOut } from "@/types";
import {
  PRESETS,
  filterSections,
  partSections,
  partStatusWords,
  presetFor,
  safeLink,
  sameAddress,
  statusChips,
  statusPageValue,
  withScheme,
} from "./statusPage";

const notice = (o: Record<string, unknown> = {}) => ({
  name: "Elevated errors", status: "investigating", update: "We are looking", updated_at: "2026-01-01T10:00:00Z", url: null, ...o,
});

const live = (value: unknown, o: Partial<ResultOut> = {}): ResultOut => ({
  type: "status_page", label: "Service status", ok: true, check_id: null, value, ...o,
} as ResultOut);

const dev = (value: unknown, o: Partial<LiveDevice> = {}): LiveDevice => ({
  id: 1, name: "GitHub", host: "githubstatus.com", kind: "thirdparty", status: "UP", notes: null,
  enabled: true, interval_s: 120, fail_threshold: 1, timeout_ms: 10000, liveness: "status_page",
  liveness_port: null, url: "https://www.githubstatus.com", snmp: null, status_parts: null, created_at: "", updated_at: "",
  since: null, consecutive_failures: 0, checks: [], results: [live(value)], latency: [], ...o,
});

const page = (o: Record<string, unknown> = {}) => ({
  reachable: true, page_name: "GitHub", description: "All good", parts: [], more_parts: 0, incidents: [], maintenances: [], ...o,
  // The server's flag: on whenever a maintenance notice is shown, unless the test says otherwise.
  maintenance: ((o.maintenances as unknown[] | undefined)?.length ?? 0) > 0, ...o,
});

describe("statusPageValue", () => {
  test("reads a reachable page and an unreachable one", () => {
    expect(statusPageValue(dev(page()))).toEqual(page());
    expect(statusPageValue(dev({ reachable: false }))).toEqual({ reachable: false });
  });

  test("null when absent or malformed", () => {
    expect(statusPageValue(dev(page(), { results: [] }))).toBeNull();
    expect(statusPageValue(dev(null))).toBeNull();
    expect(statusPageValue(dev("text"))).toBeNull();
    expect(statusPageValue(dev({ reachable: true }))).toBeNull();
    expect(statusPageValue(dev(page({ parts: "x" })))).toBeNull();
    expect(statusPageValue(dev(page({ more_parts: "3" })))).toBeNull();
  });

  test("drops malformed list entries", () => {
    const v = statusPageValue(
      dev(page({
        parts: [{ id: "a", name: "API", status: "operational" }, { id: 1 }, null],
        incidents: [notice(), { status: "x" }, "no"],
        maintenances: [notice({ name: "Upgrade", update: null, updated_at: null, url: null }), 5],
      })),
    );
    expect(v).toMatchObject({ reachable: true });
    if (!v || !v.reachable) throw new Error("unreachable");
    expect(v.parts).toEqual([{ id: "a", name: "API", status: "operational" }]);
    expect(v.incidents).toHaveLength(1);
    expect(v.maintenances).toHaveLength(1);
  });
});

describe("partStatusWords", () => {
  test("known and unknown words", () => {
    expect(partStatusWords("operational")).toBe("Operational");
    expect(partStatusWords("partial_outage")).toBe("Partial outage");
    expect(partStatusWords("under_maintenance")).toBe("Under maintenance");
    expect(partStatusWords("missing")).toBe("No longer listed");
    expect(partStatusWords("weird_new_state")).toBe("Weird new state");
  });
});

describe("safeLink", () => {
  test("only http and https", () => {
    expect(safeLink("https://a.example/x")).toBe("https://a.example/x");
    expect(safeLink("http://a.example")).toBe("http://a.example");
    expect(safeLink("javascript:alert(1)")).toBeNull();
    expect(safeLink("not a url")).toBeNull();
    expect(safeLink(null)).toBeNull();
  });
});

describe("statusChips", () => {
  test("nothing to report gives none", () => {
    expect(statusChips(dev(page()))).toEqual([]);
    expect(statusChips(dev(null))).toEqual([]);
  });

  test("a maintenance gives one neutral chip titled with its name", () => {
    const chips = statusChips(dev(page({ maintenances: [notice({ name: "DB upgrade" })] })));
    expect(chips).toEqual([{ text: "Maintenance", tone: "neutral", title: "DB upgrade: We are looking" }]);
  });

  test("a maintenance without notices shows from the flag, titled with the parts then the description", () => {
    const parts = [
      { id: "a", name: "Actions", status: "under_maintenance" },
      { id: "b", name: "Pages", status: "partial_outage" },
      { id: "c", name: "Git", status: "under_maintenance" },
    ];
    expect(statusChips(dev(page({ maintenance: true, parts })))).toEqual([{ text: "Maintenance", tone: "neutral", title: "Actions; Git" }]);
    expect(statusChips(dev(page({ maintenance: true, description: "Under Maintenance" })))).toEqual([
      { text: "Maintenance", tone: "neutral", title: "Under Maintenance" },
    ]);
    expect(statusChips(dev(page({ maintenance: false, parts })))).toEqual([]);
  });

  test("a result stored before the flag existed falls back to the notices", () => {
    const { maintenance: _drop, ...old } = page({ maintenances: [notice({ name: "Old" })] });
    expect(statusChips(dev(old))[0]).toMatchObject({ text: "Maintenance" });
    expect(statusChips(dev({ ...old, maintenance: "yes" }))[0]).toMatchObject({ text: "Maintenance" });
    expect(statusChips(dev(old, {}))).toHaveLength(1);
    expect(statusChips(dev({ ...old, maintenances: [] }))).toEqual([]);
  });

  test("several maintenances stay one chip with all names", () => {
    const chips = statusChips(dev(page({ maintenances: [notice({ name: "A", update: null }), notice({ name: "B", update: null })] })));
    expect(chips).toEqual([{ text: "Maintenance", tone: "neutral", title: "A; B" }]);
  });

  test("an incident is warn when the device is up or degraded, bad when down", () => {
    const value = page({ incidents: [notice({ name: "Outage" })] });
    expect(statusChips(dev(value, { status: "DEGRADED" }))[0]).toMatchObject({ text: "Outage", tone: "warn" });
    expect(statusChips(dev(value, { status: "UP" }))[0]).toMatchObject({ text: "Outage", tone: "warn" });
    expect(statusChips(dev(value, { status: "DOWN" }))[0]).toMatchObject({ text: "Outage", tone: "bad" });
  });

  test("at most two incidents, then maintenance", () => {
    const value = page({
      incidents: [notice({ name: "I1" }), notice({ name: "I2" }), notice({ name: "I3" })],
      maintenances: [notice({ name: "M" })],
    });
    expect(statusChips(dev(value)).map((c) => c.text)).toEqual(["I1", "I2", "Maintenance"]);
  });

  test("unreachable page gives a warn chip", () => {
    expect(statusChips(dev({ reachable: false }))).toStrictEqual([
      { text: "Status page unreachable", tone: "warn" },
    ]);
  });

  test("other kinds give none", () => {
    expect(statusChips(dev(page({ incidents: [notice()] }), { kind: "server" }))).toEqual([]);
  });
});

describe("PRESETS", () => {
  test("ten vendors in order, each an https address", () => {
    expect(PRESETS.map((p) => p.name)).toEqual([
      "GitHub", "Cloudflare", "Atlassian", "Canva", "Claude", "Docker", "Dropbox", "Duo", "OpenAI", "Zoom",
    ]);
    expect(PRESETS[0].url).toBe("https://www.githubstatus.com");
    expect(PRESETS.every((p) => p.url.startsWith("https://"))).toBe(true);
  });
});

describe("withScheme", () => {
  test("adds https, keeps a scheme, trims, leaves empty empty", () => {
    expect(withScheme("githubstatus.com")).toBe("https://githubstatus.com");
    expect(withScheme("  githubstatus.com  ")).toBe("https://githubstatus.com");
    expect(withScheme("http://a.example")).toBe("http://a.example");
    expect(withScheme("ftp://a.example")).toBe("ftp://a.example");
    expect(withScheme("")).toBe("");
    expect(withScheme("   ")).toBe("");
  });
});

describe("sameAddress and presetFor", () => {
  test("ignores scheme-less input, spaces and one trailing slash", () => {
    expect(sameAddress("www.githubstatus.com", "https://www.githubstatus.com/")).toBe(true);
    expect(sameAddress("https://a.example", "https://b.example")).toBe(false);
    expect(sameAddress("http://a.example", "https://a.example")).toBe(false);
    expect(presetFor("https://status.openai.com/")?.name).toBe("OpenAI");
    expect(presetFor("https://nope.example")).toBeUndefined();
    expect(presetFor("")).toBeUndefined();
  });

  test("compares scheme and host[:port] only, in any case, like the server", () => {
    expect(sameAddress("https://x.com", "https://x.com/history")).toBe(true);
    expect(sameAddress("https://X.com/a?b=1#c", "HTTPS://x.COM")).toBe(true);
    expect(sameAddress("x.com/history", "https://x.com")).toBe(true);
    expect(sameAddress("https://x.com:8443/a", "https://x.com/a")).toBe(false);
    expect(sameAddress("https://x.com", "https://www.x.com")).toBe(false);
    expect(sameAddress("not an address", "not an address/")).toBe(true);
    expect(sameAddress("not an address", "another one")).toBe(false);
    expect(presetFor("https://status.openai.com/history")?.name).toBe("OpenAI");
    expect(presetFor("STATUS.openai.com/x/y")?.name).toBe("OpenAI");
  });
});

describe("partSections", () => {
  const listed = [
    { id: "1", name: "Actions", group: "Core" },
    { id: "2", name: "Standalone", group: null },
    { id: "3", name: "API", group: "Edge" },
    { id: "4", name: "Actions", group: "Edge" },
  ];

  test("ungrouped first without a heading, groups in page order", () => {
    expect(partSections(listed, []).map((s) => [s.heading, s.parts.map((p) => p.id)])).toEqual([
      [null, ["2"]],
      ["Core", ["1"]],
      ["Edge", ["3", "4"]],
    ]);
  });

  test("picked parts the page no longer lists go last under their own heading", () => {
    const sections = partSections(listed, [{ id: "1", name: "Actions" }, { id: "gone", name: "Old thing" }]);
    expect(sections.at(-1)).toEqual({ heading: "No longer listed", parts: [{ id: "gone", name: "Old thing" }] });
  });
});

describe("filterSections", () => {
  const sections = partSections(
    [
      { id: "1", name: "Actions", group: "Core" },
      { id: "2", name: "Git", group: "Core" },
      { id: "3", name: "API", group: "Edge" },
    ],
    [],
  );

  test("matches part or group names, case-insensitive and trimmed", () => {
    expect(filterSections(sections, "  ACTI ").flatMap((s) => s.parts.map((p) => p.id))).toEqual(["1"]);
    expect(filterSections(sections, "core").flatMap((s) => s.parts.map((p) => p.id))).toEqual(["1", "2"]);
    expect(filterSections(sections, "")).toBe(sections);
    expect(filterSections(sections, "zzz")).toEqual([]);
  });
});
