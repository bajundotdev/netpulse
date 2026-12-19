import { beforeEach, describe, expect, it, vi } from "vitest";

// setup.ts replaces this module for component tests; here the real one is under test.
vi.unmock("@/features/overlayScrollbars");

const { OverlayScrollbars, destroy, bars } = vi.hoisted(() => {
  const bar = () => document.createElement("div");
  const bars = { vertical: bar(), horizontal: bar() };
  const destroy = vi.fn();
  const OverlayScrollbars = vi.fn((_target: unknown, _options: unknown) => ({
    destroy,
    elements: () => ({
      scrollbarVertical: { scrollbar: bars.vertical },
      scrollbarHorizontal: { scrollbar: bars.horizontal },
    }),
  }));
  return { OverlayScrollbars, destroy, bars };
});
vi.mock("overlayscrollbars", () => ({ OverlayScrollbars }));

const { draw } = await vi.importActual<typeof import("./overlayScrollbars")>("./overlayScrollbars");

const optionsOf = () => (OverlayScrollbars.mock.calls[0]![1] as { scrollbars: Record<string, unknown> });

beforeEach(() => OverlayScrollbars.mockClear());

describe("draw", () => {
  it("draws on the page through document.body and always shows its bar", () => {
    draw(document.body);
    expect(OverlayScrollbars.mock.calls[0]![0]).toBe(document.body);
    expect(optionsOf().scrollbars.visibility).toBe("visible");
  });

  it("uses an ordinary element as its own viewport and shows the bar only on overflow", () => {
    const element = document.createElement("div");
    draw(element);
    expect(OverlayScrollbars.mock.calls[0]![0]).toEqual({ target: element, elements: { viewport: element } });
    expect(optionsOf().scrollbars.visibility).toBe("auto");
  });

  it("keeps focus where it is when a bar is pressed", () => {
    draw(document.createElement("div"));
    for (const bar of [bars.vertical, bars.horizontal]) {
      const down = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
      bar.dispatchEvent(down);
      expect(down.defaultPrevented).toBe(true);
    }
  });

  it("returns the cleanup that destroys the instance", () => {
    draw(document.createElement("div"))();
    expect(destroy).toHaveBeenCalledTimes(1);
  });
});
