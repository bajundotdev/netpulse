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
        autoHide: "move",
        autoHideDelay: 1000,
        clickScroll: "instant",
      },
    },
  );
  return () => instance.destroy();
}
