import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import InterfacesSection from "./InterfacesSection";
import type { InterfaceOut, LiveDevice } from "@/types";

const { listInterfaces, interfaceChanges, interfaceSamples, attachScrollbars } = vi.hoisted(() => ({
  attachScrollbars: vi.fn(),
  listInterfaces: vi.fn(),
  interfaceChanges: vi.fn(),
  interfaceSamples: vi.fn(),
}));
vi.mock("@/api/client", () => ({ listInterfaces, interfaceChanges, interfaceSamples }));
vi.mock("@/features/scrollbars", () => ({ attachScrollbars }));

const row = (over: Partial<InterfaceOut>): InterfaceOut => ({
  if_index: 1,
  name: "Gi1/0/1",
  alias: "uplink to core",
  speed_bps: 1_000_000_000,
  status: "up",
  status_since: "2020-01-01T00:00:00Z",
  in_bps: 1_500_000,
  out_bps: 500,
  in_err: 1,
  out_err: 2,
  in_disc: 3,
  out_disc: 4,
  ...over,
});

const rows: InterfaceOut[] = [
  row({}),
  row({ if_index: 2, name: "Gi1/0/2", alias: "printer", status: "down", in_bps: null, out_bps: null, in_err: null, out_err: null }),
  row({ if_index: 3, name: "Gi1/0/3", alias: null, status: "disabled" }),
];

const device = {
  id: 7,
  name: "sw1",
  enabled: true,
  checks: [{ id: 5, type: "snmp_if", enabled: true, params: { if_indexes: [1] } }],
  results: [],
} as unknown as LiveDevice;

function setup(dev: LiveDevice = device) {
  return render(<InterfacesSection device={dev} />);
}

beforeEach(() => {
  attachScrollbars.mockReset().mockReturnValue(() => {});
  listInterfaces.mockReset().mockResolvedValue(rows);
});
afterEach(() => vi.useRealTimers());

describe("InterfacesSection", () => {
  it("draws scrollbars on the interface list", async () => {
    setup();
    await screen.findByText("Gi1/0/1");
    expect(attachScrollbars).toHaveBeenCalledWith(screen.getByRole("region", { name: "Interface list" }));
  });

  it("renders the columns and one row per interface with status tones", async () => {
    setup();
    expect(await screen.findByText("Gi1/0/1")).toBeInTheDocument();
    expect(listInterfaces).toHaveBeenCalledWith(7);
    for (const h of ["Name", "Description", "Status", "Speed", "In", "Out", "Errors", "Since"]) {
      expect(screen.getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    const table = screen.getByRole("table");
    expect(within(table).getByText("Up")).toHaveClass("bg-emerald-500");
    expect(within(table).getByText("Down")).toHaveClass("bg-red-500");
    expect(within(table).getByText("Disabled")).toHaveClass("bg-zinc-500");
    expect(screen.getAllByText("1 Gb/s", { selector: "td" })[0]).toBeInTheDocument();
    expect(screen.getAllByText("1.5 Mb/s")[0]).toBeInTheDocument();
    const errs = screen.getAllByText("3", { selector: "td" })[0]!;
    expect(errs).toHaveAttribute("title", expect.stringContaining("in errors 1"));
  });

  it("shows the summary in the header", async () => {
    setup();
    expect(await screen.findByText("1 up · 1 down · 1 disabled")).toBeInTheDocument();
  });

  it("filters by status button and search", async () => {
    setup();
    await screen.findByText("Gi1/0/1");
    await userEvent.click(screen.getByRole("button", { name: "Down" }));
    expect(screen.getByRole("button", { name: "Down" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Gi1/0/1")).not.toBeInTheDocument();
    expect(screen.getByText("Gi1/0/2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    await userEvent.type(screen.getByPlaceholderText("Search name or description"), "uplink");
    expect(screen.getByText("Gi1/0/1")).toBeInTheDocument();
    expect(screen.queryByText("Gi1/0/2")).not.toBeInTheDocument();
    await userEvent.clear(screen.getByPlaceholderText("Search name or description"));
    await userEvent.type(screen.getByPlaceholderText("Search name or description"), "zzz");
    expect(screen.getByText("No interfaces match")).toBeInTheDocument();
  });

  it("lets the live result override a stale status", async () => {
    const live = {
      ...device,
      results: [{ type: "snmp_if", label: "if", ok: true, check_id: 5, value: { "1": { name: "Gi1/0/1", status: "down", admin: "up" } } }],
    } as unknown as LiveDevice;
    setup(live);
    await screen.findByText("Gi1/0/1");
    expect(within(screen.getByRole("table")).getAllByText("Down")).toHaveLength(2);
    expect(screen.getByText("2 down · 1 disabled")).toBeInTheDocument();
  });

  it("tags watched interfaces with alert", async () => {
    setup();
    await screen.findByText("Gi1/0/1");
    const tags = screen.getAllByText("alert");
    expect(tags).toHaveLength(1);
    expect(within(screen.getByText("Gi1/0/1").closest("tr")!).getByText("alert")).toBeInTheDocument();
  });

  it("keeps the last data and shows a note when a refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setup();
    await screen.findByText("Gi1/0/1");
    listInterfaces.mockRejectedValue(new Error("boom"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(listInterfaces).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Couldn't refresh interfaces")).toBeInTheDocument();
    expect(screen.getByText("Gi1/0/1")).toBeInTheDocument();
  });

  it("first load failure shows the note with no table", async () => {
    listInterfaces.mockRejectedValue(new Error("boom"));
    setup();
    expect(await screen.findByText("Couldn't refresh interfaces")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("renders nothing and fetches nothing without an enabled snmp_if check", () => {
    const none = { ...device, checks: [{ id: 5, type: "snmp_if", enabled: false, params: {} }] } as unknown as LiveDevice;
    const { container } = setup(none);
    expect(container).toBeEmptyDOMElement();
    expect(listInterfaces).not.toHaveBeenCalled();
  });

  it("starts clean when the device changes", async () => {
    const { rerender } = setup();
    await screen.findByText("Gi1/0/1");
    await userEvent.type(screen.getByPlaceholderText("Search name or description"), "printer");
    listInterfaces.mockReset().mockReturnValue(new Promise(() => {}));
    rerender(<InterfacesSection device={{ ...device, id: 8 } as LiveDevice} />);
    expect(listInterfaces).toHaveBeenCalledWith(8);
    expect(screen.queryByText("Gi1/0/1")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Search name or description")).not.toBeInTheDocument();
  });

  it("shows other status words in amber and — for errors without a sample", async () => {
    listInterfaces.mockResolvedValue([row({ if_index: 9, name: "Gi9", status: "testing", in_err: null, out_err: null })]);
    setup();
    await screen.findByText("Gi9");
    const table = screen.getByRole("table", { name: "Interfaces" });
    expect(within(table).getByText("Testing")).toHaveClass("bg-amber-500");
    expect(within(table).getAllByText("—").length).toBeGreaterThan(0);
    expect(within(table).getByText("Gi9").closest("tr")!.querySelector("td[title]")).toHaveTextContent("—");
    expect(screen.getByRole("region", { name: "Interface list" })).toHaveAttribute("tabindex", "0");
  });

  it("stops refreshing on unmount", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { unmount } = setup();
    await screen.findByText("Gi1/0/1");
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120_000);
    });
    expect(listInterfaces).toHaveBeenCalledTimes(1);
  });
});

describe("InterfacesSection history and export", () => {
  it("expands one row at a time under its own row and collapses on a second click", async () => {
    const { interfaceChanges, interfaceSamples } = await import("@/api/client");
    vi.mocked(interfaceChanges).mockResolvedValue([]);
    vi.mocked(interfaceSamples).mockResolvedValue([]);
    const user = userEvent.setup();
    setup();
    const first = await screen.findByRole("button", { name: "Gi1/0/1 history" });
    expect(first).toHaveAttribute("aria-expanded", "false");
    await user.click(first);
    expect(first).toHaveAttribute("aria-expanded", "true");
    expect(interfaceChanges).toHaveBeenCalledWith(7, 1, "24h");
    expect(interfaceSamples).toHaveBeenCalledWith(7, 1, "24h");
    expect(await screen.findByText("No changes in this period")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    const idx = rows.findIndex((r) => within(r).queryByText("Gi1/0/1"));
    expect(within(rows[idx + 1]).getByText("No changes in this period")).toBeInTheDocument();
    const second = screen.getByRole("button", { name: "Gi1/0/2 history" });
    await user.click(second);
    expect(first).toHaveAttribute("aria-expanded", "false");
    expect(second).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText("No changes in this period")).toHaveLength(1);
    await user.click(second);
    expect(screen.queryByText("No changes in this period")).toBeNull();
  });

  it("exports only the interfaces the filter shows", async () => {
    const user = userEvent.setup();
    setup();
    await screen.findByText("Gi1/0/1");
    await user.click(screen.getByRole("button", { name: "Down" }));
    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    await user.click(screen.getByRole("radio", { name: "Only the 1 shown" }));
    const href = screen.getByText("Download").closest("a")!.getAttribute("href")!;
    expect(new URL(href, "http://x").searchParams.getAll("if_index")).toEqual(["2"]);
  });
});
