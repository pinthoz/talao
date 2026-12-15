// Edits on the printed slip: the shown reading changes at once, the history is
// told 600 ms after the last keystroke (one save per pause, not per key), or at
// once for a pick (the category, the items' sum as the total).
// cancel() drops a save not sent yet (before deleting the reading).
// save() sends a new reading (with its photo); `saving` says how the last save
// of the reading went ("a guardar…", "guardado", "não guardado"), and retry()
// sends the latest again (with the photo, when that is what failed).
import { useCallback, useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import type { FieldKey, Reading } from "../../lib/types";

export type EditKey = FieldKey | "receipt_category";
export type SaveState = "saving" | "saved" | "failed";
type Photo = string | Promise<string>;

export interface SlipEdit {
  (field: EditKey, value: string, now?: boolean): void;
  cancel: () => void;
  save: (reading: Reading, photo?: Photo) => Promise<void>;
  retry: () => void;
  /** The last save, and the reading it was for. */
  saving: { id: string; state: SaveState } | null;
}

export function useDebouncedEdit(
  setReading: Dispatch<SetStateAction<Reading | null>>,
  /** Resolves null (or rejects) when the reading was not saved. */
  keep: (reading: Reading, photo?: Photo) => Promise<unknown>,
): SlipEdit {
  const timer = useRef(0);
  const pending = useRef<Reading | null>(null);
  const latest = useRef<Reading | null>(null);
  // The photo of a new reading, until it is saved; sent again only after a failure
  // (the history's queue keeps it for the saves queued behind the first).
  const photo = useRef<{ id: string; data: Photo; due: boolean } | null>(null);
  const sent = useRef(0);
  const [saving, setSaving] = useState<SlipEdit["saving"]>(null);

  const send = useCallback(async (reading: Reading) => {
    const n = ++sent.current;
    const withPhoto = photo.current?.id === reading.id && photo.current.due ? photo.current : null;
    if (withPhoto) withPhoto.due = false;
    setSaving({ id: reading.id, state: "saving" });
    let ok: boolean;
    try { ok = (await keep(reading, withPhoto?.data)) !== null; } catch { ok = false; }
    if (withPhoto && photo.current === withPhoto) {
      if (ok) photo.current = null; else withPhoto.due = true;
    }
    if (n === sent.current) setSaving({ id: reading.id, state: ok ? "saved" : "failed" });
  }, [keep]);

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    if (pending.current) void send(pending.current);
    pending.current = null;
  }, [send]);

  useEffect(() => flush, [flush]); // save what is left when leaving

  const cancel = useCallback(() => {
    window.clearTimeout(timer.current);
    pending.current = null;
    sent.current += 1; // a save still on its way says nothing any more
    setSaving(null);
  }, []);

  const edit = useCallback((field: EditKey, value: string, now = false) => {
    setReading((reading) => {
      if (!reading) return reading;
      const updated = field === "receipt_category"
        ? { ...reading, receipt_category: value, edited: true }
        : { ...reading, fields: { ...reading.fields, [field]: value }, edited: true };
      pending.current = updated;
      latest.current = updated;
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(flush, now ? 0 : 600);
      return updated;
    });
  }, [setReading, flush]);

  const save = useCallback((reading: Reading, data?: Photo) => {
    latest.current = reading;
    photo.current = data ? { id: reading.id, data, due: true } : null;
    return send(reading);
  }, [send]);

  const retry = useCallback(() => {
    window.clearTimeout(timer.current);
    pending.current = null;
    if (latest.current) void send(latest.current);
  }, [send]);

  return useMemo(() => Object.assign((field: EditKey, value: string, now?: boolean) => edit(field, value, now),
    { cancel, save, retry, saving }), [edit, cancel, save, retry, saving]);
}
