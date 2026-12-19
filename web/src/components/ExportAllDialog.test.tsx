import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { exportAllUrl } from "@/features/exportAll";
import ExportAllDialog from "./ExportAllDialog";

const NOW = Date.parse("2026-12-18T12:00:00Z");
const HOUR = 3_600_000;

const link = () => screen.getByText("Download ZIP").closest("a")!;
const box = (name: string) => screen.getByRole("checkbox", { name });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => vi.useRealTimers());

describe("ExportAllDialog", () => {
  it("renders nothing while closed", () => {
    render(<ExportAllDialog open={false} onOpenChange={() => {}} />);
    expect(screen.queryByText("Download ZIP")).toBeNull();
  });

  it("offers the periods with the last 24 hours selected", () => {
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    for (const label of ["Last 24 hours", "Last 7 days", "Last 30 days", "Last 90 days", "Custom"]) {
      expect(screen.getByRole("radio", { name: label })).toBeInTheDocument();
    }
    expect(screen.getByRole("radio", { name: "Last 24 hours" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Last 7 days" })).not.toBeChecked();
  });

  it("ticks everything except traffic and notes its size", () => {
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    for (const name of ["Events", "Status history", "Interface changes", "Devices"]) {
      expect(box(name)).toBeChecked();
    }
    expect(box("Interface traffic")).not.toBeChecked();
    expect(screen.getByText("Large: about 3 MB per busy port for 14 days")).toBeInTheDocument();
  });

  it("links to the ZIP for the current choices", () => {
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    const a = link();
    expect(a).toHaveAttribute("download");
    expect(a.getAttribute("href")).toBe(
      exportAllUrl(new Date(NOW - 24 * HOUR), new Date(NOW), ["events", "status", "changes", "devices"]),
    );
  });

  it("follows the period and the ticked parts", async () => {
    const user = userEvent.setup();
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    await user.click(screen.getByRole("radio", { name: "Last 30 days" }));
    await user.click(box("Interface traffic"));
    await user.click(box("Events"));
    expect(link().getAttribute("href")).toBe(
      exportAllUrl(new Date(NOW - 720 * HOUR), new Date(NOW), ["status", "changes", "traffic", "devices"]),
    );
  });

  it("takes the time again at click, and stays open", async () => {
    const onOpenChange = vi.fn();
    render(<ExportAllDialog open onOpenChange={onOpenChange} />);
    vi.setSystemTime(NOW + 60 * 60_000);
    const a = link();
    a.addEventListener("click", (e) => e.preventDefault()); // jsdom cannot navigate
    fireEvent.click(a);
    expect(a.getAttribute("href")).toBe(
      exportAllUrl(new Date(NOW + 60 * 60_000 - 24 * HOUR), new Date(NOW + 60 * 60_000), [
        "events",
        "status",
        "changes",
        "devices",
      ]),
    );
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("disables the link and says why when nothing is ticked", async () => {
    const user = userEvent.setup();
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    for (const name of ["Events", "Status history", "Interface changes", "Devices"]) await user.click(box(name));
    const a = link();
    expect(a).toHaveAttribute("aria-disabled", "true");
    expect(a).not.toHaveAttribute("href");
    expect(screen.getByText("Tick at least one log to export")).toBeInTheDocument();
    expect(fireEvent.click(a)).toBe(false); // click is cancelled, nothing happens
  });

  it("rejects a custom range where From is not before To", async () => {
    const user = userEvent.setup();
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    await user.click(screen.getByRole("radio", { name: "Custom" }));
    expect(link()).toHaveAttribute("aria-disabled", "true");
    const [from, to] = Array.from(document.querySelectorAll<HTMLInputElement>('input[type="datetime-local"]'));
    fireEvent.change(from!, { target: { value: "2026-12-10T10:00" } });
    fireEvent.change(to!, { target: { value: "2026-12-10T09:00" } });
    expect(link()).toHaveAttribute("aria-disabled", "true");
    expect(link()).not.toHaveAttribute("href");
    expect(screen.getByText("From must be before To")).toBeInTheDocument();
    fireEvent.change(to!, { target: { value: "2026-12-10T11:00" } });
    expect(link().getAttribute("href")).toBe(
      exportAllUrl(new Date("2026-12-10T10:00"), new Date("2026-12-10T11:00"), [
        "events",
        "status",
        "changes",
        "devices",
      ]),
    );
    expect(screen.queryByText("From must be before To")).toBeNull();
  });
});
