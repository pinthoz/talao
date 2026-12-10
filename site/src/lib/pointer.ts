// Whether the screen is touched (a phone or a tablet) rather than used with a mouse.
import { useSyncExternalStore } from "react";

const QUERY = "(pointer: coarse)";

function subscribe(change: () => void): () => void {
  const media = window.matchMedia?.(QUERY);
  media?.addEventListener("change", change);
  return () => media?.removeEventListener("change", change);
}

/** True on a touch screen: there the photo comes from the camera first, the gallery second. */
export function useTouch(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia?.(QUERY).matches ?? false, () => false);
}
