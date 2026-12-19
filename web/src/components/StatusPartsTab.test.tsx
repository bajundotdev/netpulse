import { useState } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import StatusPartsTab from "./StatusPartsTab";
import type { PartsChoice } from "@/features/statusPage";
import type { StatusPageOut } from "@/types";

const { readStatusPage, attachScrollbars } = vi.hoisted(() => ({ readStatusPage: vi.fn(), attachScrollbars: vi.fn() }));

vi.mock("@/features/scrollbars", () => ({ attachScrollbars }));
vi.mock("@/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/client")>();
  return { ...actual, readStatusPage };
});

import { ApiError } from "@/api/client";

const page = (parts: StatusPageOut["parts"], url = "https://www.githubstatus.com"): StatusPageOut => ({
  url, name: "GitHub", description: "", parts,
});

const PARTS = [
  { id: "s", name: "Standalone", group: null },
  { id: "a", name: "Actions", group: "Core" },
  { id: "g", name: "Git Operations", group: "Core" },
  { id: "z1", name: "API", group: "Zoom Meetings" },
  { id: "z2", name: "API", group: "Zoom Phone" },
];

function Harness({ url = "https://www.githubstatus.com", initial = { mode: "parts", picked: [] } as PartsChoice, error = null as string | null, spy = vi.fn() }) {
  const [value, setValue] = useState(initial);
  const [address, setAddress] = useState(url);
  return (
    <>
      <button type="button" onClick={() => setAddress("https://www.cloudflarestatus.com")}>change address</button>
      <StatusPartsTab
        url={address}
        value={value}
        onChange={(v) => {
          spy(v);
          setValue(v);
        }}
        error={error}
      />
    </>
  );
}

beforeEach(() => {
  readStatusPage.mockReset();
  attachScrollbars.mockReset().mockReturnValue(() => {});
});

describe("StatusPartsTab", () => {
  it("loads the parts under their group names and filters by part and group", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    render(<Harness />);
    expect(screen.getByRole("status")).toHaveTextContent("Reading the status page…");
    expect(await screen.findByRole("checkbox", { name: "Standalone" })).toBeInTheDocument();
    expect(readStatusPage).toHaveBeenCalledWith("https://www.githubstatus.com");
    const core = screen.getByRole("group", { name: "Core" });
    expect(within(core).getAllByRole("checkbox").map((c) => c.closest("label")?.textContent)).toEqual(["Actions", "Git Operations"]);
    expect(within(screen.getByRole("group", { name: "Zoom Phone" })).getByRole("checkbox", { name: "API" })).toBeInTheDocument();
    expect(attachScrollbars).toHaveBeenCalled();

    await userEvent.type(screen.getByRole("searchbox", { name: "Search parts" }), "  git ");
    expect(screen.queryByRole("checkbox", { name: "Actions" })).not.toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Git Operations" })).toBeInTheDocument();
    await userEvent.clear(screen.getByRole("searchbox", { name: "Search parts" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search parts" }), "zoom phone");
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    await userEvent.clear(screen.getByRole("searchbox", { name: "Search parts" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search parts" }), "nothing like it");
    expect(screen.getByText("No parts match.")).toBeInTheDocument();
  });

  it("ticks store id and name, keep ticks hidden by the search, and count them", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Actions" }));
    expect(spy).toHaveBeenLastCalledWith({ mode: "parts", picked: [{ id: "a", name: "Actions" }] });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search parts" }), "standalone");
    await userEvent.click(screen.getByRole("checkbox", { name: "Standalone" }));
    expect(screen.getByText("2 ticked")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Standalone" }));
    expect(spy).toHaveBeenLastCalledWith({ mode: "parts", picked: [{ id: "a", name: "Actions" }] });
  });

  it("Enter in the search box does not submit a surrounding form", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    const submit = vi.fn((e: { preventDefault: () => void }) => e.preventDefault());
    render(
      <form onSubmit={submit}>
        <Harness />
      </form>,
    );
    const search = await screen.findByRole("searchbox", { name: "Search parts" });
    await userEvent.type(search, "git{Enter}");
    expect(submit).not.toHaveBeenCalled();
  });

  it("hides the list with Whole service and explains the choice", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    render(<Harness initial={{ mode: "whole", picked: [] }} />);
    expect(screen.getByRole("radio", { name: "Whole service" })).toBeChecked();
    expect(screen.getByText(/Large vendors often have a small part degraded/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Only these parts" }));
    expect(await screen.findByRole("checkbox", { name: "Actions" })).toBeInTheDocument();
  });

  it("shows the blocked-save message it is given", () => {
    readStatusPage.mockReturnValue(new Promise(() => {}));
    render(<Harness error="Tick at least one part, or choose Whole service." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Tick at least one part, or choose Whole service.");
  });

  it("says when the page lists no parts, and falls back to the whole service when nothing is ticked", async () => {
    readStatusPage.mockResolvedValue(page([]));
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    expect(await screen.findByText("This page doesn't list separate parts, so the whole service is watched.")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith({ mode: "whole", picked: [] });
    expect(screen.getByRole("radio", { name: "Whole service" })).toBeChecked();
  });

  it("shows a load failure with Try again, keeps saved parts ticked, and retries", async () => {
    readStatusPage.mockRejectedValueOnce(new ApiError(422, "Couldn't read a status page at https://www.githubstatus.com (timeout)"));
    readStatusPage.mockResolvedValueOnce(page(PARTS));
    render(<Harness initial={{ mode: "parts", picked: [{ id: "a", name: "Actions" }] }} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't read a status page at https://www.githubstatus.com (timeout)");
    expect(screen.getByText("1 ticked")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("checkbox", { name: "Actions" })).toBeChecked();
    expect(readStatusPage).toHaveBeenCalledTimes(2);
  });

  it("keeps saved parts the page no longer lists, ticked under their own heading", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    render(<Harness initial={{ mode: "parts", picked: [{ id: "old", name: "Retired thing" }] }} />);
    const gone = await screen.findByRole("group", { name: "No longer listed" });
    const box = within(gone).getByRole("checkbox", { name: "Retired thing" });
    expect(box).toBeChecked();
    await userEvent.click(box);
    expect(screen.getByText("0 ticked")).toBeInTheDocument();
  });

  it("asks for an address first and makes no request without one", () => {
    render(<Harness url="  " />);
    expect(screen.getByText("Enter the status page address on the General tab first.")).toBeInTheDocument();
    expect(readStatusPage).not.toHaveBeenCalled();
  });

  it("adds the scheme to a bare address when reading", async () => {
    readStatusPage.mockResolvedValue(page(PARTS));
    render(<Harness url="githubstatus.com" />);
    await screen.findByRole("checkbox", { name: "Actions" });
    expect(readStatusPage).toHaveBeenCalledWith("https://githubstatus.com");
  });

  it("ignores a late answer for an old address", async () => {
    let resolveOld: (v: StatusPageOut) => void = () => {};
    readStatusPage.mockImplementationOnce(() => new Promise<StatusPageOut>((r) => (resolveOld = r)));
    readStatusPage.mockResolvedValueOnce(page([{ id: "c", name: "Workers", group: null }], "https://www.cloudflarestatus.com"));
    render(<Harness />);
    await userEvent.click(screen.getByRole("button", { name: "change address" }));
    expect(await screen.findByRole("checkbox", { name: "Workers" })).toBeInTheDocument();
    await act(async () => resolveOld(page(PARTS)));
    expect(screen.queryByRole("checkbox", { name: "Actions" })).not.toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Workers" })).toBeInTheDocument();
  });

  it("ignores an answer that arrives after it was closed", async () => {
    let resolveLate: (v: StatusPageOut) => void = () => {};
    readStatusPage.mockImplementationOnce(() => new Promise<StatusPageOut>((r) => (resolveLate = r)));
    const spy = vi.fn();
    const { unmount } = render(<Harness spy={spy} />);
    unmount();
    await act(async () => resolveLate(page([])));
    expect(spy).not.toHaveBeenCalled();
  });

  it("stops at 100 ticked parts", async () => {
    const many = Array.from({ length: 101 }, (_, i) => ({ id: `p${i}`, name: `Part ${i}`, group: null }));
    readStatusPage.mockResolvedValue(page(many));
    render(<Harness initial={{ mode: "parts", picked: many.slice(0, 100).map(({ id, name }) => ({ id, name })) }} />);
    const last = await screen.findByRole("checkbox", { name: "Part 100" });
    expect(last).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Part 0" })).toBeEnabled();
    expect(screen.getByText("You can tick up to 100 parts.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("100 ticked")).toBeInTheDocument());
  });

  it("types into 479 parts without waiting", async () => {
    const many = Array.from({ length: 479 }, (_, i) => ({ id: `p${i}`, name: `Part ${i}`, group: i % 2 ? "Odd" : "Even" }));
    readStatusPage.mockResolvedValue(page(many));
    render(<Harness />);
    await screen.findByRole("checkbox", { name: "Part 478" });
    const start = performance.now();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search parts" }), "part 47");
    await userEvent.click(screen.getByRole("checkbox", { name: "Part 47" }));
    expect(performance.now() - start).toBeLessThan(3000);
    expect(screen.getByText("1 ticked")).toBeInTheDocument();
  });
});
