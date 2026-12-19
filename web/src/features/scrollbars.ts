// The scrollbar library and its CSS are kept out of the main bundle: one shared load starts at
// the first attachScrollbars call. Until it lands, or if it never does, the area keeps its thin
// native scrollbar (see index.css).
type Library = typeof import("./overlayScrollbars");

let library: Library | null = null;
let loading: Promise<Library> | null = null;

function load(): Promise<Library> {
  loading ??= import("./overlayScrollbars").then(
    (loaded) => (library = loaded),
    (error: unknown) => {
      // Forget the failure, so the next call tries again.
      loading = null;
      throw error;
    },
  );
  return loading;
}

/**
 * Draw overlay scrollbars on an element that already scrolls. Usable as a ref callback:
 * `ref={attachScrollbars}`. Returns the cleanup, which is safe to call more than once.
 */
export function attachScrollbars(element: HTMLElement | null): () => void {
  if (!element) return () => {};
  let destroy: (() => void) | null = null;
  let cancelled = false;
  const attach = (loaded: Library) => {
    if (cancelled) return;
    try {
      destroy = loaded.draw(element);
    } catch {
      // Drawing failed: the area keeps its native scrollbar.
    }
  };
  // Once loaded, attach in the same tick, so a dialog never flashes a native bar.
  if (library) attach(library);
  else load().then(attach, () => {}); // a failed load leaves native scrolling
  return () => {
    cancelled = true;
    destroy?.();
    destroy = null;
  };
}
