import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import InterfaceHistory from "./InterfaceHistory";
import type { InterfaceChangeOut, InterfaceSampleOut } from "@/types";

const { interfaceChanges, interfaceSamples } = vi.hoisted(() => ({
  interfaceChanges: vi.fn(),
  interfaceSamples: vi.fn(),
}));
vi.mock("@/api/client", () => ({ interfaceChanges, interfaceSamples }));

const local = (iso: string) => {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

const change = (over: Partial<InterfaceChangeOut>): InterfaceChangeOut => ({
  if_index: 3,
  name: "Gi1/0/3",
  ts: "2026-12-18T10:00:00Z",
  from_status: "up",
  to_status: "down",
  duration_prev_s: 7200,
  note: null,
  ...over,
});

const sampleRow: InterfaceSampleOut = {
  if_index: 3,
  ts: "2026-12-18T10:00:00Z",
  status: "up",
  in_bps: 1000,
  out_bps: 2000,
  in_err: 0,
  out_err: 0,
  in_disc: 0,
  out_disc: 0,
  speed_bps: 1_000_000_000,
};

beforeEach(() => {
  interfaceChanges.mockReset().mockResolvedValue([
    change({}),
    change({ ts: "2026-12-18T11:30:05Z", from_status: "down", to_status: "up", duration_prev_s: null, note: "changed while NetPulse was stopped" }),
    change({ ts: "2026-12-17T08:00:00Z", duration_prev_s: 90_000 }),
  ]);
  interfaceSamples.mockReset().mockResolvedValue([sampleRow]);
});

describe("InterfaceHistory", () => {
  it("loads changes and samples for 24h by default", async () => {
    render(<InterfaceHistory deviceId={7} ifIndex={3} />);
    expect(await screen.findByText(local("2026-12-18T10:00:00Z"))).toBeInTheDocument();
    expect(interfaceChanges).toHaveBeenCalledWith(7, 3, "24h");
    expect(interfaceSamples).toHaveBeenCalledWith(7, 3, "24h");
    expect(screen.getByRole("button", { name: "24h" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("img")).toHaveAttribute("aria-label", expect.stringContaining("Traffic: peak in"));
  });

  it("lists changes newest first with from → to, duration and note", async () => {
    render(<InterfaceHistory deviceId={7} ifIndex={3} />);
    await screen.findByText(local("2026-12-18T11:30:05Z"));
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent(local("2026-12-18T11:30:05Z"));
    expect(items[0]).toHaveTextContent("down → up");
    expect(items[0]).toHaveTextContent("—");
    expect(screen.getByText("changed while NetPulse was stopped").tagName).toBe("EM");
    expect(items[1]).toHaveTextContent("up → down");
    expect(items[1]).toHaveTextContent("2 h");
    expect(items[2]).toHaveTextContent("1 d 1 h");
  });

  it("reloads both when the range changes", async () => {
    const user = userEvent.setup();
    render(<InterfaceHistory deviceId={7} ifIndex={3} />);
    await screen.findAllByRole("listitem");
    await user.click(screen.getByRole("button", { name: "7d" }));
    expect(interfaceChanges).toHaveBeenLastCalledWith(7, 3, "7d");
    expect(interfaceSamples).toHaveBeenLastCalledWith(7, 3, "7d");
    expect(screen.getByRole("button", { name: "7d" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "24h" })).toHaveAttribute("aria-pressed", "false");
  });

  it("says when nothing changed", async () => {
    interfaceChanges.mockResolvedValue([]);
    render(<InterfaceHistory deviceId={7} ifIndex={3} />);
    expect(await screen.findByText("No changes in this period")).toBeInTheDocument();
  });

  it("shows an error when loading fails", async () => {
    interfaceChanges.mockRejectedValue(new Error("boom"));
    render(<InterfaceHistory deviceId={7} ifIndex={3} />);
    expect(await screen.findByText("Couldn't load history")).toBeInTheDocument();
  });
});
