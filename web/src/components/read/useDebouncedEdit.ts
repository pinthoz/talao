// Edits on the printed slip: the shown reading changes at once, the history is
// told 600 ms after the last keystroke (one save per pause, not per key).
import { useCallback, useEffect, useRef, type Dispatch, type SetStateAction } from "react";
import type { FieldKey, Reading } from "../../lib/types";

export function useDebouncedEdit(
  setReading: Dispatch<SetStateAction<Reading | null>>,
  keep: (reading: Reading) => Promise<unknown>,
) {
  const timer = useRef(0);
  const pending = useRef<Reading | null>(null);

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    if (pending.current) void keep(pending.current);
    pending.current = null;
  }, [keep]);

  useEffect(() => flush, [flush]); // save what is left when leaving

  return useCallback((field: FieldKey, value: string) => {
    setReading((reading) => {
      if (!reading) return reading;
      const updated = { ...reading, fields: { ...reading.fields, [field]: value }, edited: true };
      pending.current = updated;
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(flush, 600);
      return updated;
    });
  }, [setReading, flush]);
}
