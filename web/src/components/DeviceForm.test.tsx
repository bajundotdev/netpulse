import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DeviceForm from "./DeviceForm";

const { createDevice, updateDevice, addCheck, updateCheck, deleteCheck, readStatusPage, attachScrollbars } = vi.hoisted(() => ({
  createDevice: vi.fn(),
  updateDevice: vi.fn(),
  addCheck: vi.fn(),
  updateCheck: vi.fn(),
  deleteCheck: vi.fn(),
  readStatusPage: vi.fn(),
  attachScrollbars: vi.fn(),
}));

vi.mock("@/features/scrollbars", () => ({ attachScrollbars }));

vi.mock("@/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/client")>();
  return { ...actual, createDevice, updateDevice, addCheck, updateCheck, deleteCheck, readStatusPage };
});

import { ApiError } from "@/api/client";
import type { DeviceOut } from "@/types";

function Harness({ onSaved = vi.fn(), device }: { onSaved?: () => void; device?: DeviceOut }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Add device</button>
      {open && <DeviceForm device={device} onSaved={onSaved} onClose={() => setOpen(false)} />}
    </>
  );
}

async function openForm() {
  await userEvent.click(screen.getByRole("button", { name: "Add device" }));
  return screen.getByRole("dialog");
}

describe("DeviceForm", () => {
  beforeEach(() => {
    createDevice.mockReset();
    attachScrollbars.mockReset().mockReturnValue(() => {});
  });

  it("draws scrollbars on the window", async () => {
    render(<Harness />);
    const dialog = await openForm();
    expect(attachScrollbars).toHaveBeenCalledWith(dialog);
  });

  it("opens on the General tab", async () => {
    render(<Harness />);
    const dialog = await openForm();
    expect(within(dialog).getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true");
    expect(within(dialog).getByLabelText("Name")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Host or IP")).toBeInTheDocument();
  });

  it("adds the eight Domain Controller ports from the preset", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.click(within(dialog).getByRole("tab", { name: "Ports" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Domain Controller preset" }));
    expect(within(dialog).getAllByRole("button", { name: /^Remove port / })).toHaveLength(8);
    expect(within(dialog).getByRole("tab", { name: "Ports (8)" })).toBeInTheDocument();
    for (const p of [53, 88, 135, 389, 445, 636, 3268, 3389]) {
      expect(within(dialog).getByRole("button", { name: `Remove port ${p}` })).toBeInTheDocument();
    }
  });

  it("shows the server's 422 message beside the Host field", async () => {
    createDevice.mockRejectedValue(
      new ApiError(422, [{ loc: ["body", "host"], msg: "Value error, not a valid hostname" }]),
    );
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "dc01");
    await userEvent.type(within(dialog).getByLabelText("Host or IP"), "bad host");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const host = within(dialog).getByLabelText("Host or IP");
    await waitFor(() => expect(host).toHaveAttribute("aria-invalid", "true"));
    expect(host).toHaveAccessibleDescription("not a valid hostname");
    expect(within(dialog).getByLabelText("Name")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("shows an error that belongs to no field in an alert", async () => {
    createDevice.mockRejectedValue(new ApiError(409, "Name already used"));
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "dc01");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Name already used");
  });

  it("closes on Escape", async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole("button", { name: "Add device" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("DeviceForm website kind", () => {
  beforeEach(() => createDevice.mockReset());

  it("swaps Host for URL, hides liveness and restores Host when switching back", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "web");
    expect(within(dialog).getByLabelText("URL")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Host or IP")).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Liveness check")).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(null);
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveAttribute("placeholder", "30");
    expect(within(dialog).getByLabelText("Timeout (ms)")).toHaveAttribute("placeholder", "10000");
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "server");
    expect(within(dialog).getByLabelText("Host or IP")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Liveness check")).toHaveValue("ping");
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(5);
  });

  it("creates a website with the URL, http liveness, server defaults and its HTTP checks", async () => {
    createDevice.mockResolvedValue({});
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "ADFS");
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "web");
    await userEvent.type(within(dialog).getByLabelText("URL"), "https://sts.example.org/adfs");
    await userEvent.click(within(dialog).getByRole("tab", { name: "HTTP" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add HTTP check" }));
    await userEvent.type(within(dialog).getByLabelText("URL"), "https://sts.example.org/adfs/ls");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createDevice).toHaveBeenCalled());
    const body = createDevice.mock.calls[0][0] as Record<string, unknown>;
    expect(body).toMatchObject({ name: "ADFS", kind: "web", url: "https://sts.example.org/adfs", liveness: "http" });
    expect("host" in body).toBe(false);
    expect("interval_s" in body).toBe(false);
    expect("timeout_ms" in body).toBe(false);
    expect(body.checks).toEqual([
      expect.objectContaining({ type: "http", params: expect.objectContaining({ url: "https://sts.example.org/adfs/ls" }) }),
    ]);
  });

  it("blocks saving a check with a bad URL and opens the HTTP tab", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "x");
    await userEvent.type(within(dialog).getByLabelText("Host or IP"), "h");
    await userEvent.click(within(dialog).getByRole("tab", { name: "HTTP" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add HTTP check" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/http:\/\/ or https:\/\/ URL/);
    expect(createDevice).not.toHaveBeenCalled();
    const url = within(dialog).getByLabelText("URL");
    expect(url).toHaveAttribute("aria-invalid", "true");
    expect(url).toHaveAccessibleDescription("Enter an http:// or https:// URL");
    expect(url).toHaveFocus();
  });

  it("focuses the invalid field when already on the HTTP tab, and clears the error on edit", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "x");
    await userEvent.type(within(dialog).getByLabelText("Host or IP"), "h");
    await userEvent.click(within(dialog).getByRole("tab", { name: "HTTP" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add HTTP check" }));
    await userEvent.type(within(dialog).getByLabelText("URL"), "https://a.example.org/");
    await userEvent.clear(within(dialog).getByLabelText("Slow after (ms)"));
    await userEvent.type(within(dialog).getByLabelText("Slow after (ms)"), "0");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const slow = within(dialog).getByLabelText("Slow after (ms)");
    await waitFor(() => expect(slow).toHaveAttribute("aria-invalid", "true"));
    expect(slow).toHaveFocus();
    expect(within(dialog).getByLabelText("URL")).not.toHaveAttribute("aria-invalid", "true");
    await userEvent.type(slow, "5");
    expect(slow).not.toHaveAttribute("aria-invalid", "true");
  });
});


const GITHUB = "https://www.githubstatus.com";

const saved = (o: Partial<DeviceOut> = {}): DeviceOut => ({
  id: 9, name: "GitHub", host: "githubstatus.com", kind: "thirdparty", enabled: true, interval_s: 120, fail_threshold: 1,
  timeout_ms: 10000, liveness: "status_page", liveness_port: null, url: GITHUB, snmp: null, notes: null, status_parts: null,
  checks: [], created_at: "", updated_at: "", ...o,
});

const server = (o: Partial<DeviceOut> = {}): DeviceOut => ({ ...saved(), name: "dc01", host: "10.0.0.1", kind: "dc", liveness: "ping", url: null, interval_s: 5, fail_threshold: 2, timeout_ms: 1000, ...o });

const PAGE_PARTS = [
  { id: "a", name: "Actions", group: "Core" },
  { id: "g", name: "Git Operations", group: "Core" },
  { id: "w", name: "Webhooks", group: null },
];

async function chooseVendor(dialog: HTMLElement) {
  await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "thirdparty");
}

describe("DeviceForm third-party kind", () => {
  beforeEach(() => {
    for (const f of [createDevice, updateDevice, addCheck, updateCheck, deleteCheck, readStatusPage]) f.mockReset();
    attachScrollbars.mockReset().mockReturnValue(() => {});
    readStatusPage.mockResolvedValue({ url: GITHUB, name: "GitHub", description: "", parts: PAGE_PARTS });
  });

  it("offers presets then Other, an address, only General and Parts, and the server defaults as placeholders", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await chooseVendor(dialog);
    const service = within(dialog).getByLabelText("Service");
    expect(within(service).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "GitHub", "Cloudflare", "Atlassian", "Canva", "Claude", "Docker", "Dropbox", "Duo", "OpenAI", "Zoom", "Other status page",
    ]);
    expect(service).toHaveValue("other");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue("");
    expect(within(dialog).queryByLabelText("Host or IP")).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Liveness check")).not.toBeInTheDocument();
    expect(within(dialog).getAllByRole("tab").map((t) => t.textContent)).toEqual(["General", "Parts"]);
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveAttribute("placeholder", "120");
    expect(within(dialog).getByLabelText("Fail threshold")).toHaveAttribute("placeholder", "1");
    expect(within(dialog).getByLabelText("Timeout (ms)")).toHaveAttribute("placeholder", "10000");
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(null);
    expect(within(dialog).getByLabelText("Fail threshold")).toHaveValue(null);
    expect(within(dialog).getByLabelText("Timeout (ms)")).toHaveValue(null);
  });

  it("a preset fills the address, and the name only while it is empty or the last preset's name", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await chooseVendor(dialog);
    const name = within(dialog).getByLabelText("Name");
    const service = within(dialog).getByLabelText("Service");
    await userEvent.selectOptions(service, "GitHub");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue(GITHUB);
    expect(name).toHaveValue("GitHub");
    await userEvent.selectOptions(service, "Zoom");
    expect(name).toHaveValue("Zoom");
    await userEvent.type(name, " office");
    await userEvent.selectOptions(service, "Duo");
    expect(name).toHaveValue("Zoom office");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue("https://status.duo.com");
    await userEvent.selectOptions(service, "other");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue("");
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "status.example.org");
    expect(service).toHaveValue("other");
    await userEvent.clear(within(dialog).getByLabelText("Status page address"));
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "https://www.githubstatus.com/");
    expect(service).toHaveValue("GitHub");
  });

  it("saves the whole service with no checks, snmp, host or empty numbers, even with ports typed earlier", async () => {
    createDevice.mockResolvedValue(saved());
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.click(within(dialog).getByRole("tab", { name: "Ports" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Domain Controller preset" }));
    await userEvent.type(within(dialog).getByLabelText("Add TCP port"), "99999");
    await userEvent.click(within(dialog).getByRole("tab", { name: "General" }));
    await chooseVendor(dialog);
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "GitHub");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createDevice).toHaveBeenCalledTimes(1));
    expect(createDevice).toHaveBeenCalledWith({
      name: "GitHub", kind: "thirdparty", url: GITHUB, liveness: "status_page", status_parts: null,
    });
    expect(addCheck).not.toHaveBeenCalled();
  });

  it("adds the scheme, sends numbers and notes only when filled in", async () => {
    createDevice.mockResolvedValue(saved());
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Mine");
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Status page address"), " status.example.org ");
    await userEvent.type(within(dialog).getByLabelText("Interval (s)"), "60");
    await userEvent.type(within(dialog).getByLabelText("Fail threshold"), "2");
    await userEvent.type(within(dialog).getByLabelText("Timeout (ms)"), "5000");
    await userEvent.type(within(dialog).getByLabelText("Notes"), "ours");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createDevice).toHaveBeenCalled());
    expect(createDevice).toHaveBeenCalledWith({
      name: "Mine", kind: "thirdparty", url: "https://status.example.org", liveness: "status_page", status_parts: null,
      interval_s: 60, fail_threshold: 2, timeout_ms: 5000, notes: "ours",
    });
  });

  it("blanks untouched numbers going to the kind, keeps typed ones and restores defaults leaving it", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Interval (s)"), "45");
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "web");
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(45);
    expect(within(dialog).getByLabelText("Fail threshold")).toHaveValue(2);
    expect(within(dialog).getByLabelText("Timeout (ms)")).toHaveValue(null);
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "thirdparty");
    expect(within(dialog).getByLabelText("Fail threshold")).toHaveValue(null);
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(45);
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "server");
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveValue(45);
    expect(within(dialog).getByLabelText("Fail threshold")).toHaveValue(2);
    expect(within(dialog).getByLabelText("Timeout (ms)")).toHaveValue(1000);
    expect(within(dialog).getByLabelText("Liveness check")).toHaveValue("ping");
  });

  it("disables Kind when editing a third-party service and leaves the kind out for other devices", async () => {
    const { unmount } = render(<Harness device={saved()} />);
    let dialog = await openForm();
    const kind = within(dialog).getByLabelText("Kind");
    expect(kind).toBeDisabled();
    expect(within(kind).getAllByRole("option").map((o) => o.textContent)).toEqual(["Third-party service"]);
    unmount();
    render(<Harness device={server()} />);
    dialog = await openForm();
    expect(within(dialog.querySelector("#device-kind") as HTMLElement).queryByRole("option", { name: "Third-party service" })).toBeNull();
    expect(within(dialog).getByLabelText("Kind")).toBeEnabled();
  });

  it("shows the server's 422 text and keeps the dialog open", async () => {
    createDevice.mockRejectedValue(new ApiError(422, "Couldn't read a status page at https://x (timeout)"));
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "X");
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "x");
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Couldn't read a status page at https://x (timeout)")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows a server error about the address under the address field", async () => {
    createDevice.mockRejectedValue(new ApiError(422, [{ loc: ["body", "url"], msg: "Value error, only http and https" }]));
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "X");
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "ftp://x");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(within(dialog).getByLabelText("Status page address")).toHaveAccessibleDescription("only http and https"));
  });

  it("shows a status_parts error in the general alert, not under Name", async () => {
    createDevice.mockRejectedValue(new ApiError(422, [{ loc: ["body", "status_parts", 0, "name"], msg: "Value error, too long" }]));
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "X");
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "x");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("too long");
    expect(within(dialog).getByLabelText("Name")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("blocks saving 'Only these parts' with none ticked, opens Parts, and clears the message on change", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "GH");
    await chooseVendor(dialog);
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "GitHub");
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    await userEvent.click(within(dialog).getByRole("radio", { name: "Only these parts" }));
    await userEvent.click(within(dialog).getByRole("tab", { name: "General" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(createDevice).not.toHaveBeenCalled();
    expect(within(dialog).getByRole("tab", { name: "Parts" })).toHaveAttribute("aria-selected", "true");
    expect(await within(dialog).findByText("Tick at least one part, or choose Whole service.")).toBeInTheDocument();
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Actions" }));
    expect(within(dialog).queryByText("Tick at least one part, or choose Whole service.")).not.toBeInTheDocument();
  });

  it("saves the ticked parts and labels the tab with their count", async () => {
    createDevice.mockResolvedValue(saved());
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "GH");
    await chooseVendor(dialog);
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "GitHub");
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    await userEvent.click(within(dialog).getByRole("radio", { name: "Only these parts" }));
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Actions" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Webhooks" }));
    expect(within(dialog).getByRole("tab", { name: "Parts (2)" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createDevice).toHaveBeenCalled());
    expect(createDevice).toHaveBeenCalledWith({
      name: "GH", kind: "thirdparty", url: GITHUB, liveness: "status_page",
      status_parts: [{ id: "a", name: "Actions" }, { id: "w", name: "Webhooks" }],
    });
  });

  it("changing the address to a different one clears the ticks and keeps the mode", async () => {
    render(<Harness device={saved({ status_parts: [{ id: "a", name: "Actions" }] })} />);
    const dialog = await openForm();
    expect(within(dialog).getByRole("tab", { name: "Parts (1)" })).toBeInTheDocument();
    const address = within(dialog).getByLabelText("Status page address");
    await userEvent.type(address, "/");
    expect(within(dialog).getByRole("tab", { name: "Parts (1)" })).toBeInTheDocument();
    // a path is the same site for the server, so the ticks stay and the text stays as typed
    await userEvent.type(address, "history");
    expect(address).toHaveValue(`${GITHUB}/history`);
    expect(within(dialog).getByRole("tab", { name: "Parts (1)" })).toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "Zoom");
    expect(within(dialog).getByRole("tab", { name: "Parts" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    expect(within(dialog).getByRole("radio", { name: "Only these parts" })).toBeChecked();
  });

  it("edits with one update call and no port or check calls, sending notes null when cleared", async () => {
    updateDevice.mockResolvedValue(saved());
    render(<Harness device={saved({ notes: "old", status_parts: [{ id: "a", name: "Actions" }] })} />);
    const dialog = await openForm();
    await userEvent.click(within(dialog).getByRole("tab", { name: "General" }));
    await userEvent.clear(within(dialog).getByLabelText("Notes"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateDevice).toHaveBeenCalledTimes(1));
    expect(updateDevice).toHaveBeenCalledWith(9, {
      name: "GitHub", kind: "thirdparty", url: GITHUB, liveness: "status_page", status_parts: [{ id: "a", name: "Actions" }],
      interval_s: 120, fail_threshold: 1, timeout_ms: 10000, notes: null,
    });
    for (const f of [addCheck, updateCheck, deleteCheck]) expect(f).not.toHaveBeenCalled();
  });

  it("saves even when the status page cannot be read, if the parts are untouched", async () => {
    readStatusPage.mockRejectedValue(new ApiError(422, "Couldn't read a status page at https://www.githubstatus.com (timeout)"));
    updateDevice.mockResolvedValue(saved());
    render(<Harness device={saved({ status_parts: [{ id: "a", name: "Actions" }] })} />);
    const dialog = await openForm();
    await userEvent.click(within(dialog).getByRole("tab", { name: "General" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateDevice).toHaveBeenCalled());
  });

  async function saveFromPartsTab(rejection: ApiError) {
    createDevice.mockRejectedValue(rejection);
    render(<Harness />);
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Name"), "X");
    await chooseVendor(dialog);
    await userEvent.type(within(dialog).getByLabelText("Status page address"), "x");
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    return dialog;
  }

  it("a field error shown on General is reached from the Parts tab", async () => {
    const dialog = await saveFromPartsTab(new ApiError(422, [{ loc: ["body", "interval_s"], msg: "Value error, at least 30" }]));
    await waitFor(() => expect(within(dialog).getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true"));
    expect(within(dialog).getByLabelText("Interval (s)")).toHaveAccessibleDescription("at least 30");
  });

  it("an error for a field this kind does not show goes to the general alert", async () => {
    const dialog = await saveFromPartsTab(new ApiError(422, [{ loc: ["body", "host"], msg: "Value error, bad host" }]));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("bad host");
  });

  it("clears the address and ticks when the kind moves between website, third-party and others", async () => {
    render(<Harness />);
    const dialog = await openForm();
    const kind = () => within(dialog).getByLabelText("Kind");
    await chooseVendor(dialog);
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "GitHub");
    expect(within(dialog).getByLabelText("Name")).toHaveValue("GitHub");
    await userEvent.selectOptions(kind(), "web");
    expect(within(dialog).getByLabelText("URL")).toHaveValue("");
    expect(within(dialog).getByLabelText("Name")).toHaveValue("");
    await userEvent.type(within(dialog).getByLabelText("Name"), "My site");
    await userEvent.type(within(dialog).getByLabelText("URL"), "https://site.example");
    await userEvent.selectOptions(kind(), "server");
    await userEvent.selectOptions(kind(), "web");
    expect(within(dialog).getByLabelText("URL")).toHaveValue("https://site.example");
    await userEvent.selectOptions(kind(), "thirdparty");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue("");
    expect(within(dialog).getByLabelText("Name")).toHaveValue("My site");
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "Zoom");
    await userEvent.selectOptions(kind(), "server");
    await userEvent.selectOptions(kind(), "thirdparty");
    expect(within(dialog).getByLabelText("Status page address")).toHaveValue("");
  });

  it("clears the ticks with the address when the kind changes", async () => {
    render(<Harness />);
    const dialog = await openForm();
    await chooseVendor(dialog);
    await userEvent.selectOptions(within(dialog).getByLabelText("Service"), "GitHub");
    await userEvent.click(within(dialog).getByRole("tab", { name: "Parts" }));
    await userEvent.click(within(dialog).getByRole("radio", { name: "Only these parts" }));
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Actions" }));
    await userEvent.click(within(dialog).getByRole("tab", { name: "General" }));
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "web");
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind"), "thirdparty");
    expect(within(dialog).getByRole("tab", { name: "Parts" })).toBeInTheDocument();
  });
});
