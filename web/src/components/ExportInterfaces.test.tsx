import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ExportInterfaces from "./ExportInterfaces";

const NOW = Date.parse("2026-12-18T12:00:00Z");

async function open(selected = [1, 2]) {
  const user = userEvent.setup();
  render(<ExportInterfaces deviceId={7} selected={selected} />);
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  return user;
}
const href = () => screen.getByText("Download").closest("a")!.getAttribute("href");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => vi.useRealTimers());

describe("ExportInterfaces", () => {
  it("is closed until the button is clicked", async () => {
    render(<ExportInterfaces deviceId={7} selected={[1]} />);
    expect(screen.queryByText("Download")).toBeNull();
    const user = userEvent.setup();
    const btn = screen.getByRole("button", { name: "Export CSV" });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    await user.click(btn);
    expect(screen.getByText("Download")).toBeInTheDocument();
    expect(btn).toHaveAttribute("aria-expanded", "true");
    await user.click(btn);
    expect(screen.queryByText("Download")).toBeNull();
  });

  it("builds the changes URL for the last 24 hours, all interfaces", async () => {
    await open();
    const url = new URL(href()!, "http://x");
    expect(url.pathname).toBe("/api/devices/7/interfaces/export.csv");
    expect(url.searchParams.get("what")).toBe("changes");
    expect(url.searchParams.get("end")).toBe(new Date(NOW).toISOString());
    expect(url.searchParams.get("start")).toBe(new Date(NOW - 24 * 3600_000).toISOString());
    expect(url.searchParams.getAll("if_index")).toEqual([]);
    expect(screen.getByText("Download").closest("a")).toHaveAttribute("download");
  });

  it("switches to traffic, 7 days and only the shown interfaces", async () => {
    const user = await open([4, 9]);
    await user.click(screen.getByRole("radio", { name: "Traffic" }));
    await user.click(screen.getByRole("radio", { name: "Last 7 days" }));
    await user.click(screen.getByRole("radio", { name: "Only the 2 shown" }));
    const url = new URL(href()!, "http://x");
    expect(url.searchParams.get("what")).toBe("traffic");
    expect(url.searchParams.get("start")).toBe(new Date(NOW - 7 * 86_400_000).toISOString());
    expect(url.searchParams.getAll("if_index")).toEqual(["4", "9"]);
  });

  it("uses a custom from–to range", async () => {
    const user = await open();
    await user.click(screen.getByRole("radio", { name: "Custom" }));
    const a = screen.getByText("Download").closest("a")!;
    expect(a).toHaveAttribute("aria-disabled", "true");
    expect(a).not.toHaveAttribute("href");
    await user.type(screen.getByLabelText("From"), "2026-12-17T08:00");
    await user.type(screen.getByLabelText("To"), "2026-12-17T20:30");
    const url = new URL(href()!, "http://x");
    expect(url.searchParams.get("start")).toBe(new Date(2026, 11, 17, 8, 0).toISOString());
    expect(url.searchParams.get("end")).toBe(new Date(2026, 11, 17, 20, 30).toISOString());
    expect(screen.getByText("Download").closest("a")).not.toHaveAttribute("aria-disabled", "true");
  });

  it("disables the download when from is not before to", async () => {
    const user = await open();
    await user.click(screen.getByRole("radio", { name: "Custom" }));
    await user.type(screen.getByLabelText("From"), "2026-12-17T20:00");
    await user.type(screen.getByLabelText("To"), "2026-12-17T20:00");
    const a = screen.getByText("Download").closest("a")!;
    expect(a).toHaveAttribute("aria-disabled", "true");
    expect(a).not.toHaveAttribute("href");
  });

  it("refuses to export when the filter shows no interfaces", async () => {
    const user = await open([]);
    await user.click(screen.getByRole("radio", { name: "Only the 0 shown" }));
    const a = screen.getByText("Download").closest("a")!;
    expect(a).toHaveAttribute("aria-disabled", "true");
    expect(a).not.toHaveAttribute("href");
  });

  it("takes the 24 h window at click time", async () => {
    const user = await open();
    const a = screen.getByText("Download").closest("a")!;
    vi.setSystemTime(NOW + 3 * 3600_000);
    const stop = (e: Event) => e.preventDefault();
    document.addEventListener("click", stop);
    await user.click(a);
    document.removeEventListener("click", stop);
    const url = new URL(a.getAttribute("href")!, "http://x");
    expect(url.searchParams.get("end")).toBe(new Date(NOW + 3 * 3600_000).toISOString());
  });

  it("sends no if_index when the rows shown are all of the device's interfaces", async () => {
    const all = Array.from({ length: 600 }, (_, i) => i + 1);
    const user = userEvent.setup();
    render(<ExportInterfaces deviceId={7} selected={all} total={600} />);
    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    await user.click(screen.getByRole("radio", { name: "Only the 600 shown" }));
    expect(new URL(href()!, "http://x").searchParams.getAll("if_index")).toEqual([]);
    expect(screen.queryByText(/Narrow the filter/)).toBeNull();
  });

  it("blocks a filtered export of more than 500 interfaces and says why", async () => {
    const some = Array.from({ length: 501 }, (_, i) => i + 1);
    const user = userEvent.setup();
    render(<ExportInterfaces deviceId={7} selected={some} total={600} />);
    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    await user.click(screen.getByRole("radio", { name: "Only the 501 shown" }));
    const a = screen.getByText("Download").closest("a")!;
    expect(a).toHaveAttribute("aria-disabled", "true");
    expect(a).not.toHaveAttribute("href");
    expect(screen.getByText("Narrow the filter to 500 interfaces or fewer, or export all")).toBeInTheDocument();
  });
});
