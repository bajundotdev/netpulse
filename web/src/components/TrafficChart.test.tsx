import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import TrafficChart from "./TrafficChart";
import type { InterfaceSampleOut } from "@/types";

const T0 = Date.parse("2026-12-18T10:00:00Z");
const sample = (minute: number, over: Partial<InterfaceSampleOut> = {}): InterfaceSampleOut => ({
  if_index: 1,
  ts: new Date(T0 + minute * 60_000).toISOString(),
  status: "up",
  in_bps: 1000,
  out_bps: 500,
  in_err: 0,
  out_err: 0,
  in_disc: 0,
  out_disc: 0,
  speed_bps: 1_000_000_000,
  ...over,
});

describe("TrafficChart", () => {
  it("summarises the peaks in the aria-label", () => {
    render(
      <TrafficChart
        range="1h" now={T0 + 6 * 60_000}
        samples={[sample(0), sample(1, { in_bps: 2_500_000, out_bps: 1_200 }), sample(2)]}
      />,
    );
    expect(screen.getByRole("img")).toHaveAttribute(
      "aria-label",
      "Traffic: peak in 2.5 Mb/s, peak out 1.2 kb/s",
    );
  });

  it("breaks the line where samples are more than 90 s apart", () => {
    const { container } = render(
      <TrafficChart range="1h" now={T0 + 6 * 60_000} samples={[sample(0), sample(1), sample(2), sample(5), sample(6)]} />,
    );
    expect(container.querySelectorAll('path[data-line="in"]')).toHaveLength(2);
    expect(container.querySelectorAll('path[data-line="out"]')).toHaveLength(2);
  });

  it("keeps one line when samples are a minute apart", () => {
    const { container } = render(<TrafficChart range="1h" now={T0 + 6 * 60_000} samples={[sample(0), sample(1), sample(2)]} />);
    expect(container.querySelectorAll('path[data-line="in"]')).toHaveLength(1);
  });

  it("draws error and discard bars only for minutes that have them", () => {
    const { container } = render(
      <TrafficChart range="1h" now={T0 + 6 * 60_000} samples={[sample(0), sample(1, { in_err: 2, out_disc: 1 }), sample(2)]} />,
    );
    expect(container.querySelectorAll("rect[data-bar]")).toHaveLength(1);
  });

  it("shows a legend", () => {
    render(<TrafficChart range="1h" now={T0 + 6 * 60_000} samples={[sample(0)]} />);
    expect(screen.getByText("In")).toBeInTheDocument();
    expect(screen.getByText("Out")).toBeInTheDocument();
  });

  it("says so when there are no samples", () => {
    render(<TrafficChart range="24h" now={T0} samples={[]} />);
    expect(screen.getByText("No traffic recorded in this period")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("leaves empty space after the last sample when the device went quiet", () => {
    const { container } = render(
      <TrafficChart range="1h" now={T0 + 50 * 60_000} samples={[sample(0), sample(1), sample(2)]} />,
    );
    const d = container.querySelector('path[data-line="in"]')!.getAttribute("d")!;
    const xs = [...d.matchAll(/[ML]([\d.]+),/g)].map((m) => Number(m[1]));
    // window is 60 min wide; the last sample is 48 min before "now", so x stays far from the right edge
    expect(Math.max(...xs)).toBeLessThanOrEqual(600 * 0.2);
  });

  it("draws a lone sample as a dot, inside the window at the right edge", () => {
    const { container } = render(<TrafficChart range="1h" now={T0} samples={[sample(0)]} />);
    expect(container.querySelectorAll("path[data-line]")).toHaveLength(0);
    const dot = container.querySelector('path[data-dot="in"]')!;
    expect(dot.getAttribute("d")).toMatch(/^M600\.0,/);
    expect(dot).toHaveAttribute("stroke-linecap", "round");
    expect(container.querySelector("svg")).toHaveAttribute("overflow", "visible");
  });

  it("handles all-zero traffic", () => {
    render(
      <TrafficChart range="1h" now={T0 + 6 * 60_000} samples={[sample(0, { in_bps: 0, out_bps: 0 }), sample(1, { in_bps: 0, out_bps: 0 })]} />,
    );
    expect(screen.getByRole("img")).toHaveAttribute("aria-label", "Traffic: peak in 0 b/s, peak out 0 b/s");
  });

  it("still draws samples stamped after now (client clock behind the server)", () => {
    const { container } = render(
      <TrafficChart range="1h" now={T0} samples={[sample(1), sample(2, { in_bps: 5_000_000 })]} />,
    );
    expect(screen.getByRole("img")).toHaveAttribute("aria-label", expect.stringContaining("peak in 5.0 Mb/s"));
    expect(container.querySelectorAll('path[data-line="in"]')).toHaveLength(1);
  });
});
