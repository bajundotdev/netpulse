# Overlay scrollbars that hide when not in use

Approach chosen 2026-12-19 ("use OverlayScrollbars").

## Why

The browser's default scrollbars are bulky, above all on Windows, where NetPulse runs. The
operator wants a thin scrollbar that floats over the content and disappears when it is not
being used.

## Goals

- A thin, rounded scrollbar drawn over the content. It takes up no width, so nothing shifts
  when it appears.
- It shows while scrolling or moving the mouse over the area, and fades out 1 second after
  the last movement.
- It can be dragged, and clicking its track scrolls.
- It follows the light and dark themes.
- It is used everywhere NetPulse scrolls:
  - the page;
  - the event log;
  - the device details, device form and Export all windows;
  - the interface table, in both directions.

## Rules

- **Scrolling stays native:** mouse wheel, touchpad, touch, keyboard and find-in-page work as
  before. The library only draws the bar.
- **Nothing depends on it:** until the library has loaded, or if it cannot load, the areas
  still scroll with a thin native scrollbar.
- **Windows keep working:** focus stays where it is today, the page behind an open window does
  not scroll, and the interface table header stays in place.
- **Reduced motion:** with that system setting on, the bar appears and disappears without a
  fade.
- **Bundle:** the library loads after the first render. The main JS stays at or under 127 kB
  gzip.

## Non-goals

- Smooth or inertia scrolling that replaces the browser's own.
- Dropdown lists, which already hide their scrollbar.
- A setting to turn it off.

## Approaches considered

- **A. OverlayScrollbars (chosen).** MIT licence, no dependencies of its own. It behaves the
  same in Chrome, Edge and Firefox on Windows and macOS.
- **B. Styled CSS only.** No library, but on Windows the bar still takes up a strip of space,
  and it cannot fade.
- **C. Radix ScrollArea.** Needs wrapper elements in each place and does not cover the page.

## How it is built (our calls)

- **One dependency:** `overlayscrollbars` 2.17.1. The separate React wrapper is not needed:
  one small hook attaches the library to an existing element and removes it on unmount.
- **No new wrapper elements:** each scrolling element is its own viewport, so the windows'
  layout and the sticky table header keep their current structure.
- **Colours** come from the existing theme variables, so no theme switching code is needed.
