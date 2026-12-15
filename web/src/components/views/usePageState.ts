import { useEffect, useRef } from "react";

/** The stylesheet reads the page's state from <body data-state>; views other
 *  than reading set "page" (or "done" when they show a printed slip). */
export function usePageState(state: "page" | "done" = "page") {
  useEffect(() => {
    document.body.dataset.state = state;
    return () => { document.body.dataset.state = "empty"; };
  }, [state]);
}

const APP = "talão";

/** The tab's title for a view, "<view> · talão" (the history, a tab among many,
 *  says which page it is); back to "talão" when the view closes. */
export function useRouteTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · ${APP}` : APP;
    return () => { document.title = APP; };
  }, [title]);
}

/** After a move to another view (not on the first load), focus goes to the new
 *  view's <h1>, so a screen reader reads where it is and Tab goes on from the top,
 *  not from the link left behind in the header. The frame gives the path: the URL
 *  changes before (or as) the view renders, and a view still opening (a reading
 *  being fetched) gets its heading a moment later, so it is looked for a while. */
export function useRouteFocus(path: string) {
  const last = useRef(path);
  useEffect(() => {
    if (last.current === path) return;
    last.current = path;
    let frame = 0;
    let tries = 90;   // about a second and a half
    // Focus someone moved meanwhile (typing, a click) is left where it is.
    const before = document.activeElement;
    const focus = () => {
      const heading = document.querySelector<HTMLElement>("main h1");
      if (!heading) { if (--tries > 0) frame = requestAnimationFrame(focus); return; }
      const now = document.activeElement;
      if (now !== before && now !== document.body && now !== null) return;
      if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    };
    frame = requestAnimationFrame(focus);
    return () => cancelAnimationFrame(frame);
  }, [path]);
}
