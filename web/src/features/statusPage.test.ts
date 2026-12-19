import { describe, expect, test } from "vitest";
import type { LiveDevice, ResultOut } from "@/types";
import { partStatusWords, safeLink, statusChips, statusPageValue } from "./statusPage";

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
    expect(statusChips(dev({ reachable: false }))).toEqual([
      { text: "Status page unreachable", tone: "warn", title: undefined },
    ]);
  });

  test("other kinds give none", () => {
    expect(statusChips(dev(page({ incidents: [notice()] }), { kind: "server" }))).toEqual([]);
  });
});
