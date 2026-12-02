import { useEffect } from "react";

/** The stylesheet reads the page's state from <body data-state>; views other
 *  than reading set "page" (or "done" when they show a printed slip). */
export function usePageState(state: "page" | "done" = "page") {
  useEffect(() => {
    document.body.dataset.state = state;
    return () => { document.body.dataset.state = "empty"; };
  }, [state]);
}
