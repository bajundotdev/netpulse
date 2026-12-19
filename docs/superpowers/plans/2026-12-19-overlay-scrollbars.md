# Overlay Scrollbars Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** thin scrollbars that float over the content and fade out when not in use, everywhere
NetPulse scrolls.

**Architecture:** one function, `attachScrollbars(element)`, draws OverlayScrollbars on an
existing scrolling element and returns a cleanup function. React 19 ref callbacks call it
directly. The library and its CSS are one lazy chunk, loaded after the first render.

**Tech Stack:** React 19, TypeScript strict, Vite, Tailwind 4, Vitest + Testing Library, `overlayscrollbars` 2.17.1.

**Spec:** `docs/superpowers/specs/2026-12-19-overlay-scrollbars-design.md`

## Global Constraints

- **Dependency:** add only `overlayscrollbars` at exactly `2.17.1`. No React wrapper package.
- **Options:** `scrollbars: { theme: "os-theme-netpulse", autoHide: "move", autoHideDelay: 1000,
  clickScroll: "instant" }`. `"instant"` needs no extra plugin.
- **In place:** the scrolling element is its own viewport (`elements: { viewport: element }`),
  except for the page, where the target is `document.body`. No new wrapper elements.
- **Fallback:** until the library has loaded, or if it fails to load, areas scroll with a thin
  native scrollbar. A failed load never throws or logs an unhandled rejection.
- **Windows (dialogs):** focus behaviour is unchanged, and the page behind an open dialog does
  not scroll.
- **Reduced motion:** no fade when `prefers-reduced-motion: reduce` is set.
- **Colours:** from the existing theme variables, in light and dark.
- **Bundle:** main `index-*.js` at or under 127 kB gzip; the library is not in it.
- **Attribution:** no AI attribution in code, commits or docs.

## Review Focus

1. **An element removed before the library finishes loading:** nothing is attached to it, and
   nothing leaks. Owned by Task 1, test `does not attach after cleanup`.
2. **The library fails to load:** native scrolling stays, with no unhandled rejection. Owned by
   Task 1, test `a failed load leaves native scrolling`.
3. **The page behind an open dialog:** it does not scroll with wheel or keyboard, although the
   library sets its own overflow on `<html>`. Owned by Task 1 (CSS), checked in the browser.
4. **The device details window's focus rule:** it still focuses the window itself, not Delete.
   Owned by Task 2; the existing DeviceDetail focus test stays unmodified and green.
5. **The interface table's sticky header and keyboard scrolling:** both still work. Owned by
   Task 2, checked in the browser.

---

### Task 1: `attachScrollbars` and the page scrollbar

**Files:**
- Create: `web/src/features/scrollbars.ts`, `web/src/features/overlayScrollbars.ts`,
  `web/src/features/overlayScrollbars.css`
- Modify: `web/package.json`, `web/package-lock.json`, `web/src/main.tsx`, `web/src/index.css`,
  the Vitest setup file
- Test: `web/src/features/scrollbars.test.ts`

**Interfaces:**
- Produces, in `features/scrollbars.ts` (in the main bundle, no static library import):
  - `attachScrollbars(element: HTMLElement | null): () => void`. It is a stable module-level
    function, usable as `ref={attachScrollbars}`. For `null` it returns a no-op.
    - The first call starts the one shared load of `./overlayScrollbars`. Once that module is
      loaded, later calls attach at once, in the same tick, so a dialog never flashes a native
      bar.
    - Cleanup destroys the instance, or cancels the attach if the module is still loading.
    - After a failed load, the next call tries again.
- Produces, in `features/overlayScrollbars.ts` (the lazy chunk): imports the library, its CSS
  and `overlayScrollbars.css`, and exports `draw(element: HTMLElement): () => void`.

- [ ] **Step 1:** Install with `npm install --save-exact overlayscrollbars@2.17.1` in `web/`.
- [ ] **Step 2: Write failing tests**, mocking `./overlayScrollbars` with a `draw` spy:
  - `attaches once the library has loaded`: after the load, `draw` was called once with the
    element; calling the cleanup calls the function `draw` returned.
  - `attaches in the same tick once loaded`: a second `attachScrollbars` after the load calls
    `draw` synchronously.
  - `does not attach after cleanup`: cleanup before the load resolves means `draw` is never
    called.
  - `a failed load leaves native scrolling`: a rejecting load does not throw or cause an
    unhandled rejection, cleanup is safe, and the next call loads again.
  - `null is ignored`: `attachScrollbars(null)()` does nothing and starts no load.
- [ ] **Step 3:** Run `npx vitest run src/features/scrollbars.test.ts`. Expected: FAIL (module
  not found).
- [ ] **Step 4: Implement** both modules.
  - In `main.tsx`, after `render(...)`, call `attachScrollbars(document.body)`.
  - In the Vitest setup file, mock `@/features/overlayScrollbars` globally with a no-op `draw`,
    because jsdom has no layout. The unit test uses its own mock.
  - `index.css`, base layer: a thin native fallback for every element
    (`scrollbar-width: thin`, `scrollbar-color` from the theme), and
    `html:has(> body[data-scroll-locked]) { overflow: hidden !important; }`, because the
    library sets overflow on `<html>` and Radix only locks `<body>`.
  - `overlayScrollbars.css`: class `.os-theme-netpulse` sets the library's `--os-*` variables:
    10px size, 2px padding, fully rounded handle, no track background, handle
    `color-mix(in oklab, var(--foreground) 30%, transparent)`, 45% on hover and 60% while
    dragged. Under `prefers-reduced-motion: reduce`, transitions are off for the scrollbar,
    track and handle.
- [ ] **Step 5:** Run `npm test`, `npm run typecheck`, `npm run lint` and `npm run build`.
  Expected: all pass, the library is in its own chunk, and the main JS gzip is ≤ 127 kB.
- [ ] **Step 6:** Commit `feat: page scrollbar that hides when not in use`.

### Task 2: Use it in every scrolling area

**Files:**
- Modify: `web/src/components/EventLog.tsx`, `DeviceDetail.tsx`, `DeviceForm.tsx`,
  `ExportAllDialog.tsx`, `InterfacesSection.tsx` (all in `web/src/components/`), `README.md`
- Test: the matching `*.test.tsx` files

**Interfaces:**
- Consumes: `attachScrollbars` from Task 1, as a `ref`.

- [ ] **Step 1: Write failing tests.** Mock `@/features/scrollbars` with an `attachScrollbars`
  spy. For each component, rendering it calls the spy with its scrolling element:
  - EventLog: the element that holds the events table;
  - DeviceDetail, DeviceForm and ExportAllDialog: the element with `role="dialog"`;
  - InterfacesSection: the region named "Interface list".
  - For DeviceDetail, unmounting also calls the returned cleanup.
- [ ] **Step 2:** Run those test files. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Pass `ref={attachScrollbars}` to each scrolling element.
  - DeviceDetail already has `contentRef`: use one stable callback that sets it and returns the
    cleanup, which also clears it.
  - ExportAllDialog gets `max-h-[90vh] overflow-y-auto`, like the other two windows.
- [ ] **Step 4:** Run `npm test`, `npm run typecheck`, `npm run lint` and `npm run build`.
  Expected: all pass, main JS gzip ≤ 127 kB.
- [ ] **Step 5: README.** One line under "Using it": scrollbars appear while you scroll or move
  the mouse, and hide after a second.
- [ ] **Step 6:** Commit `feat: hiding scrollbars in the event log, windows and interface table`.

### Browser check (controller)

On a free port from `~/.claude/bin/docker-ports free 8771 1`, with a scratch data folder, in
light and dark:
- the page, event log, a window and the interface table scroll with wheel and keyboard, and
  their bar appears and then hides about a second after the last movement;
- the bar can be dragged;
- with a window open, the page behind does not move;
- the interface table header stays in place;
- no console errors.
