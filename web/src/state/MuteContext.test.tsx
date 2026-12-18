import { useEffect } from "react";
import { act, render } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { MUTED_KEY } from "@/features/mutes";
import type { DeviceStatus, LiveDevice, MonitorState } from "@/types";
import { MuteProvider, useMutes } from "./MuteContext";

let current: MonitorState;
vi.mock("@/state/MonitorContext", () => ({
  useMonitor: () => ({ state: current, dispatch: vi.fn(), reload: vi.fn() }),
}));

const dev = (id: number, status: DeviceStatus) => ({ id, status }) as LiveDevice;
const mk = (list: [number, DeviceStatus][], loaded = true, stale = false): MonitorState => ({
  devices: Object.fromEntries(list.map(([id, s]) => [id, dev(id, s)])),
  order: list.map(([id]) => id),
  events: [], connected: true, stale, loadError: null, loaded,
});

let api: ReturnType<typeof useMutes>;
function Probe() {
  const value = useMutes();
  useEffect(() => {
    api = value;
  });
  return null;
}
function mount(onRinging: (n: number) => void) {
  const ui = () => (
    <MuteProvider onRinging={onRinging}>
      <Probe />
    </MuteProvider>
  );
  const r = render(ui());
  return { rerender: () => r.rerender(ui()) };
}
const stored = () => JSON.parse(localStorage.getItem(MUTED_KEY) ?? "[]") as number[];

beforeEach(() => localStorage.clear());

describe("MuteProvider", () => {
  test("counts Down devices that are not muted", () => {
    current = mk([[1, "DOWN"], [2, "DOWN"], [3, "UP"]]);
    const onRinging = vi.fn();
    mount(onRinging);
    expect(onRinging).toHaveBeenLastCalledWith(2);
    act(() => api.toggle(1));
    expect(onRinging).toHaveBeenLastCalledWith(1);
    expect(api.isMuted(1)).toBe(true);
    expect(stored()).toEqual([1]);
  });

  test("clears the mute when the device leaves Down", () => {
    localStorage.setItem(MUTED_KEY, "[1]");
    current = mk([[1, "DOWN"]]);
    const onRinging = vi.fn();
    const { rerender } = mount(onRinging);
    expect(onRinging).toHaveBeenLastCalledWith(0);
    current = mk([[1, "UP"]]);
    rerender();
    expect(stored()).toEqual([]);
    current = mk([[1, "DOWN"]]);
    rerender();
    expect(onRinging).toHaveBeenLastCalledWith(1);
  });

  test("drops the mute of a deleted device", () => {
    localStorage.setItem(MUTED_KEY, "[1]");
    current = mk([[1, "DOWN"], [2, "DOWN"]]);
    const onRinging = vi.fn();
    const { rerender } = mount(onRinging);
    expect(onRinging).toHaveBeenLastCalledWith(1);
    current = mk([]);
    rerender();
    expect(stored()).toEqual([]);
    expect(api.isMuted(1)).toBe(false);
    expect(onRinging).toHaveBeenLastCalledWith(0);
  });

  test("keeps the mute through a server restart (UNKNOWN, then DOWN again)", () => {
    localStorage.setItem(MUTED_KEY, "[1]");
    current = mk([[1, "DOWN"]]);
    const onRinging = vi.fn();
    const { rerender } = mount(onRinging);
    current = mk([[1, "UNKNOWN"]]);
    rerender();
    expect(stored()).toEqual([1]);
    current = mk([[1, "DOWN"]]);
    rerender();
    expect(api.isMuted(1)).toBe(true);
    expect(onRinging).toHaveBeenLastCalledWith(0);
  });

  test("does not prune while the stream is stale", () => {
    localStorage.setItem(MUTED_KEY, "[1]");
    current = mk([[1, "UP"]], true, true);
    mount(vi.fn());
    expect(stored()).toEqual([1]);
    expect(api.isMuted(1)).toBe(true);
  });

  test("toggling persists the mute", () => {
    current = mk([[1, "DOWN"]]);
    mount(vi.fn());
    act(() => api.toggle(1));
    expect(stored()).toEqual([1]);
    act(() => api.toggle(1));
    expect(stored()).toEqual([]);
  });

  test("keeps mutes until the first snapshot", () => {
    localStorage.setItem(MUTED_KEY, "[1]");
    current = mk([], false);
    const { rerender } = mount(vi.fn());
    expect(stored()).toEqual([1]);
    current = mk([[1, "DOWN"]]);
    rerender();
    expect(stored()).toEqual([1]);
    expect(api.isMuted(1)).toBe(true);
  });

  test("syncs mutes from another tab", () => {
    current = mk([[1, "DOWN"], [2, "DOWN"]]);
    const onRinging = vi.fn();
    mount(onRinging);
    expect(onRinging).toHaveBeenLastCalledWith(2);
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: MUTED_KEY, newValue: "[2]" }));
    });
    expect(api.isMuted(2)).toBe(true);
    expect(onRinging).toHaveBeenLastCalledWith(1);
  });

  test("a paused device does not ring", () => {
    current = mk([[1, "PAUSED"]]);
    const onRinging = vi.fn();
    mount(onRinging);
    expect(onRinging).toHaveBeenLastCalledWith(0);
  });
});
