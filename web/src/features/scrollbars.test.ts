import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Attach = (element: HTMLElement | null) => () => void;

const element = { id: "area" } as unknown as HTMLElement;
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

// Each test gets a fresh copy of the module, so the shared load state starts empty.
async function setup(factory: () => Record<string, unknown>) {
  vi.resetModules();
  vi.doMock("./overlayScrollbars", factory);
  const { attachScrollbars } = (await import("./scrollbars")) as { attachScrollbars: Attach };
  return attachScrollbars;
}

describe("attachScrollbars", () => {
  let unhandled: unknown[];
  const onUnhandled = (reason: unknown) => unhandled.push(reason);

  beforeEach(() => {
    unhandled = [];
    process.on("unhandledRejection", onUnhandled);
  });
  afterEach(() => {
    process.off("unhandledRejection", onUnhandled);
    vi.doUnmock("./overlayScrollbars");
  });

  it("attaches once the library has loaded", async () => {
    const destroy = vi.fn();
    const draw = vi.fn(() => destroy);
    const attach = await setup(() => ({ draw }));
    const cleanup = attach(element);
    expect(draw).not.toHaveBeenCalled();
    await tick();
    expect(draw).toHaveBeenCalledTimes(1);
    expect(draw).toHaveBeenCalledWith(element);
    cleanup();
    expect(destroy).toHaveBeenCalledTimes(1);
  });

  it("attaches in the same tick once loaded", async () => {
    const draw = vi.fn(() => vi.fn());
    const attach = await setup(() => ({ draw }));
    attach(element);
    await tick();
    draw.mockClear();
    attach(element);
    expect(draw).toHaveBeenCalledTimes(1);
  });

  it("does not attach after cleanup", async () => {
    const draw = vi.fn(() => vi.fn());
    const attach = await setup(() => ({ draw }));
    attach(element)();
    await tick();
    expect(draw).not.toHaveBeenCalled();
  });

  it("cleanup twice is safe, and the element can be attached again", async () => {
    const destroy = vi.fn();
    const draw = vi.fn(() => destroy);
    const attach = await setup(() => ({ draw }));
    const first = attach(element);
    await tick();
    first();
    first();
    expect(destroy).toHaveBeenCalledTimes(1);
    const second = attach(element);
    expect(draw).toHaveBeenCalledTimes(2);
    second();
    expect(destroy).toHaveBeenCalledTimes(2);
  });

  it("a failed load leaves native scrolling", async () => {
    let fail = true;
    const draw = vi.fn(() => vi.fn());
    const attach = await setup(() => {
      if (fail) throw new Error("chunk gone");
      return { draw };
    });
    const cleanup = attach(element);
    await tick();
    expect(() => cleanup()).not.toThrow();
    expect(draw).not.toHaveBeenCalled();
    expect(unhandled).toEqual([]);
    fail = false;
    attach(element);
    await tick();
    expect(draw).toHaveBeenCalledTimes(1);
  });

  it("a draw that throws leaves native scrolling, once loaded", async () => {
    const draw = vi.fn(() => {
      throw new Error("no layout");
    });
    const attach = await setup(() => ({ draw }));
    attach(element);
    await tick();
    draw.mockClear();
    let cleanup: () => void = () => {};
    expect(() => (cleanup = attach(element))).not.toThrow();
    expect(draw).toHaveBeenCalledTimes(1);
    expect(() => cleanup()).not.toThrow();
    await tick();
    expect(unhandled).toEqual([]);
  });

  it("a draw that throws leaves native scrolling, while loading", async () => {
    const draw = vi.fn(() => {
      throw new Error("no layout");
    });
    const attach = await setup(() => ({ draw }));
    const cleanup = attach(element);
    await tick();
    expect(draw).toHaveBeenCalledTimes(1);
    expect(() => cleanup()).not.toThrow();
    expect(unhandled).toEqual([]);
  });

  it("null is ignored", async () => {
    const factory = vi.fn(() => ({ draw: vi.fn() }));
    const attach = await setup(factory);
    expect(() => attach(null)()).not.toThrow();
    await tick();
    expect(factory).not.toHaveBeenCalled();
  });
});

describe("overlayScrollbars.css", () => {
  const css = readFileSync(new URL("./overlayScrollbars.css", import.meta.url), "utf8");

  it("keeps fixed windows fixed against the library's position: relative", () => {
    expect(css).toMatch(/\[data-overlayscrollbars\]\.fixed\s*\{\s*position:\s*fixed;/);
  });

  it("hides the page bar while a window locks the page", () => {
    expect(css).toMatch(/body\[data-scroll-locked\] > \.os-scrollbar\s*\{\s*display:\s*none;/);
  });

  it("keeps the handle visible in Windows contrast themes", () => {
    expect(css).toMatch(/@media \(forced-colors: active\)[\s\S]*--os-handle-bg:\s*CanvasText[\s\S]*forced-color-adjust:\s*none/);
  });
});
