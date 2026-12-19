import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { exportAllUrl } from "@/features/exportAll";
import ExportAllDialog from "./ExportAllDialog";

const { attachScrollbars } = vi.hoisted(() => ({ attachScrollbars: vi.fn() }));
vi.mock("@/features/scrollbars", () => ({ attachScrollbars }));

const NOW = Date.parse("2026-12-18T12:00:00Z");
const HOUR = 3_600_000;

const link = () => screen.getByText("Download ZIP").closest("a")!;
const box = (name: string) => screen.getByRole("checkbox", { name });

beforeEach(() => {
  attachScrollbars.mockReset().mockReturnValue(() => {});
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => vi.useRealTimers());

describe("ExportAllDialog", () => {
  it("scrolls inside the screen and draws scrollbars on the window", () => {
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    const dialog = screen.getByRole("dialog");
    expect(attachScrollbars).toHaveBeenCalledWith(dialog);
    expect(dialog).toHaveClass("max-h-[90vh]", "overflow-y-auto");
  });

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

  it("disables the link outside 1970 to 2100 and says so", async () => {
    const user = userEvent.setup();
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    await user.click(screen.getByRole("radio", { name: "Custom" }));
    const [from, to] = Array.from(document.querySelectorAll<HTMLInputElement>('input[type="datetime-local"]'));
    fireEvent.change(to!, { target: { value: "2026-12-10T11:00" } });
    fireEvent.change(from!, { target: { value: "0026-12-10T10:00" } }); // a typed year 26
    expect(link()).toHaveAttribute("aria-disabled", "true");
    expect(link()).not.toHaveAttribute("href");
    expect(screen.getByText("Use dates between 1970 and 2100")).toBeInTheDocument();
    fireEvent.change(from!, { target: { value: "2026-12-10T10:00" } });
    fireEvent.change(to!, { target: { value: "2101-01-01T00:00" } });
    expect(link()).not.toHaveAttribute("href");
    expect(screen.getByText("Use dates between 1970 and 2100")).toBeInTheDocument();
    fireEvent.change(to!, { target: { value: "2026-12-10T11:00" } });
    expect(link()).toHaveAttribute("href");
    expect(screen.queryByText("Use dates between 1970 and 2100")).toBeNull();
  });

  it("says the download starts when the file is ready", () => {
    render(<ExportAllDialog open onOpenChange={() => {}} />);
    expect(
      screen.getByText("The download starts when the file is ready. Traffic can take a few minutes."),
    ).toBeInTheDocument();
  });

  it("gives focus to the element it is told to when it closes", async () => {
    const user = userEvent.setup();
    const opener = document.createElement("button");
    document.body.append(opener);
    function Host() {
      const [open, setOpen] = useState(true);
      return <ExportAllDialog open={open} onOpenChange={setOpen} returnFocusRef={{ current: opener }} />;
    }
    render(<Host />);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(opener).toHaveFocus());
    opener.remove();
  });
});
