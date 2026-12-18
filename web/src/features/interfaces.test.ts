import { describe, expect, test } from "vitest";
import type { InterfaceOut } from "@/types";
import {
  exportUrl, filterInterfaces, formatBps, formatSpeed, mergeLiveStatus, sinceText, summarize,
} from "./interfaces";

const row = (if_index: number, name: string, status: string, alias: string | null = null): InterfaceOut => ({
  if_index, name, alias, status, speed_bps: 1e9, status_since: "2026-01-01T00:00:00Z",
  in_bps: null, out_bps: null, in_err: null, out_err: null, in_disc: null, out_disc: null,
});

describe("formatBps", () => {
  test("units and placeholders", () => {
    expect(formatBps(null)).toBe("—");
    expect(formatBps(undefined)).toBe("—");
    expect(formatBps(0)).toBe("0 b/s");
    expect(formatBps(950)).toBe("950 b/s");
    expect(formatBps(12_000)).toBe("12.0 kb/s");
    expect(formatBps(12_000_000)).toBe("12.0 Mb/s");
    expect(formatBps(1_200_000_000)).toBe("1.20 Gb/s");
  });
  test("rounds before choosing the unit", () => {
    expect(formatBps(999.5)).toBe("1.0 kb/s");
    expect(formatBps(1_000)).toBe("1.0 kb/s");
    expect(formatBps(999_949)).toBe("999.9 kb/s");
    expect(formatBps(999_999)).toBe("1.0 Mb/s");
    expect(formatBps(999_999_999)).toBe("1.00 Gb/s");
  });
  test("NaN, Infinity and negatives are placeholders", () => {
    for (const v of [NaN, Infinity, -Infinity, -1]) expect(formatBps(v)).toBe("—");
  });
});

describe("formatSpeed", () => {
  test("drops a trailing .0", () => {
    expect(formatSpeed(1e9)).toBe("1 Gb/s");
    expect(formatSpeed(10e9)).toBe("10 Gb/s");
    expect(formatSpeed(2.5e9)).toBe("2.5 Gb/s");
    expect(formatSpeed(100e6)).toBe("100 Mb/s");
    expect(formatSpeed(0)).toBe("—");
    expect(formatSpeed(null)).toBe("—");
    expect(formatSpeed(undefined)).toBe("—");
  });
  test("boundaries and invalid values", () => {
    expect(formatSpeed(999_999)).toBe("1 Mb/s");
    expect(formatSpeed(999_999_999)).toBe("1 Gb/s");
    for (const v of [NaN, Infinity, -5]) expect(formatSpeed(v)).toBe("—");
  });
});

describe("summarize", () => {
  test("up, down, disabled, then others alphabetically; zero groups omitted", () => {
    const rows = [
      ...Array(8).fill("up"), ...Array(19).fill("down"), "disabled", "testing", "dormant", "dormant",
    ].map((status) => ({ status }));
    expect(summarize(rows)).toBe("8 up · 19 down · 1 disabled · 2 dormant · 1 testing");
    expect(summarize([{ status: "down" }])).toBe("1 down");
    expect(summarize([])).toBe("");
  });
});

describe("sinceText", () => {
  test("same local date shows the clock time", () => {
    const now = new Date(2026, 5, 10, 17, 32).getTime();
    expect(sinceText(new Date(2026, 5, 10, 14, 32).toISOString(), now)).toBe("14:32 (3 h)");
    expect(sinceText(new Date(2026, 5, 10, 17, 20).toISOString(), now)).toBe("17:20 (12 min)");
  });
  test("an unparseable since is a placeholder", () => {
    expect(sinceText("not a date", Date.now())).toBe("—");
  });
  test("an earlier date shows only the duration", () => {
    const now = new Date(2026, 5, 10, 12, 0).getTime();
    expect(sinceText(new Date(2026, 5, 8, 8, 0).toISOString(), now)).toBe("2 d 4 h");
    expect(sinceText(new Date(2026, 5, 9, 23, 0).toISOString(), now)).toBe("13 h");
  });
});

describe("filterInterfaces", () => {
  const rows = [
    row(1, "Gi1/0/1", "up", "Uplink to Core"),
    row(2, "Gi1/0/2", "down"),
    row(3, "Gi1/0/3", "disabled"),
    row(4, "Gi1/0/4", "testing"),
  ];
  test("status filters; down is exactly down", () => {
    expect(filterInterfaces(rows, "all", "").map((r) => r.if_index)).toEqual([1, 2, 3, 4]);
    expect(filterInterfaces(rows, "up", "").map((r) => r.if_index)).toEqual([1]);
    expect(filterInterfaces(rows, "down", "").map((r) => r.if_index)).toEqual([2]);
    expect(filterInterfaces(rows, "disabled", "").map((r) => r.if_index)).toEqual([3]);
  });
  test("query matches name or alias, case-insensitive and trimmed", () => {
    expect(filterInterfaces(rows, "all", "  UPLINK ").map((r) => r.if_index)).toEqual([1]);
    expect(filterInterfaces(rows, "all", "gi1/0/3").map((r) => r.if_index)).toEqual([3]);
    expect(filterInterfaces(rows, "up", "gi1/0/3")).toEqual([]);
  });
});

describe("mergeLiveStatus", () => {
  test("live overrides by string key, others kept, no mutation", () => {
    const rows = [row(1, "a", "up"), row(2, "b", "up")];
    const live = { "1": { name: "a", status: "down", admin: "up" } };
    const out = mergeLiveStatus(rows, live);
    expect(out.map((r) => r.status)).toEqual(["down", "up"]);
    expect(rows[0].status).toBe("up");
    expect(out[0]).not.toBe(rows[0]);
    expect(mergeLiveStatus(rows, undefined).map((r) => r.status)).toEqual(["up", "up"]);
  });
});

describe("exportUrl", () => {
  const start = new Date("2026-06-01T00:00:00Z");
  const end = new Date("2026-06-02T00:00:00Z");
  test("repeats if_index and ISO-encodes the range", () => {
    expect(exportUrl(7, "changes", start, end, [3, 5])).toBe(
      "/api/devices/7/interfaces/export.csv?what=changes&start=2026-06-01T00%3A00%3A00.000Z" +
        "&end=2026-06-02T00%3A00%3A00.000Z&if_index=3&if_index=5",
    );
  });
  test("no if_index when the list is empty", () => {
    expect(exportUrl(7, "traffic", start, end, [])).not.toContain("if_index");
  });
});
