import { OverlayScrollbars } from "overlayscrollbars";
import "overlayscrollbars/styles/overlayscrollbars.css";
import "./overlayScrollbars.css";

/** Draw the scrollbars on `element`, which is its own viewport, or on the page for `document.body`. */
export function draw(element: HTMLElement): () => void {
  const instance = OverlayScrollbars(
    element === document.body ? element : { target: element, elements: { viewport: element } },
    {
      scrollbars: {
        theme: "os-theme-netpulse",
        // The page bar stays: a window forces overflow: hidden on <html> while it is open, and
        // "auto" would read that as no overflow and drop the bar for good.
        visibility: element === document.body ? "visible" : "auto",
        autoHide: "move",
        autoHideDelay: 1000,
        clickScroll: "instant",
      },
    },
  );
  // A press on a bar must not pull focus out of the field being typed in. Dragging and
  // click-scroll use pointer events, so they are not affected. The bars go with destroy().
  const { scrollbarVertical, scrollbarHorizontal } = instance.elements();
  for (const { scrollbar } of [scrollbarVertical, scrollbarHorizontal]) {
    scrollbar.addEventListener("mousedown", (event) => event.preventDefault());
  }
  return () => instance.destroy();
}
