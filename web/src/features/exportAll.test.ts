import { describe, expect, it } from "vitest";
import { exportAllUrl } from "./exportAll";

describe("exportAllUrl", () => {
  it("repeats include in the order given", () => {
    const url = exportAllUrl(
      new Date("2026-12-01T00:00:00Z"),
      new Date("2026-12-08T00:00:00Z"),
      ["events", "devices"],
    );
    expect(url).toBe(
      "/api/export.zip?start=2026-12-01T00%3A00%3A00.000Z&end=2026-12-08T00%3A00%3A00.000Z&include=events&include=devices",
    );
  });
});
