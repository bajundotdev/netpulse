import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(cleanup);

// jsdom has no ResizeObserver; Radix switches inside a form measure themselves with one.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// jsdom has no layout, so the scrollbar library cannot draw; keep it out of component tests.
vi.mock("@/features/overlayScrollbars", () => ({ draw: () => () => {} }));
