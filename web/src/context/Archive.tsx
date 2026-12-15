// The history: every reading is kept by the app (SQLite, on this computer), so
// it is the same in any browser and at any address. Views share it through here:
// the reading page shows the latest, and the history and spending views change
// whenever `version` does.
//
// Readings kept by older versions in this browser's localStorage are moved to
// the app once, the first time it opens.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as api from "../lib/api";
import { ARCHIVE_KEY, load, remove } from "../lib/storage";
import type { Reading } from "../lib/types";
import { t } from "../lib/i18n";
import { useToast } from "./Toasts";

const RECENT = 12;
/** `version` changes at most this often: a batch saves a photo every second or two. */
const SETTLE_MS = 1500;

interface ArchiveValue {
  /** The latest readings (for the reading page). */
  recent: Reading[];
  total: number;
  /** Bumped after changes (at most every 1.5 s), so views can fetch again. */
  version: number;
  /** Save a new reading (with its photo, which may still be on its way) or an edit (without).
   *  Saves of one reading go one after the other, and each sends its latest fields. */
  keep: (reading: Reading, photo?: string | Promise<string>, quiet?: boolean) => Promise<Reading | null>;
  remove: (id: string) => Promise<boolean>;
  /** Delete with a way back: the reading leaves the lists now and is deleted `ms`
   *  later (after `settle`, which closes the "desfazer" message). The function
   *  returned undoes it until then. A page closed meanwhile deletes nothing. */
  removeLater: (id: string, ms: number, settle?: () => void) => () => void;
  /** Readings on their way out (removeLater): the lists leave them out. */
  hidden: ReadonlySet<string>;
  clear: () => Promise<void>;
  /** Fetch again after a change made outside this context (such as removing the repeated). */
  refresh: () => Promise<void>;
}

interface SaveQueue {
  /** The last save queued (settled, never rejected). */
  tail: Promise<unknown>;
  /** The fields to send next: the latest given. */
  latest: Reading;
  /** A save that has not taken `latest` yet: later edits ride along with it. */
  waiting: Promise<Reading | null> | null;
  photo?: string | Promise<string>;
}

const ArchiveContext = createContext<ArchiveValue | null>(null);

export function ArchiveProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [recent, setRecent] = useState<Reading[]>([]);
  const [total, setTotal] = useState(0);
  const [version, setVersion] = useState(0);

  const reload = useCallback(async () => {
    try {
      const page = await api.listReadings({ sort: "read_at", order: "desc" }, RECENT);
      setRecent(page.readings);
      setTotal(page.total);
    } catch { /* the app is down; keep what we have */ }
  }, []);

  // Move the old browser-only archive into the app, once.
  useEffect(() => {
    (async () => {
      const old = load<unknown>(ARCHIVE_KEY, []);
      if (Array.isArray(old) && old.length) {
        let moved = 0;
        for (const entry of [...(old as Reading[])].reverse()) {
          try { await api.saveReading(entry); moved += 1; } catch { /* keep going */ }
        }
        if (moved === old.length) remove(ARCHIVE_KEY);
        if (moved) toast(moved === 1 ? t("1 fatura do arquivo antigo passou para o histórico")
          : t("{n} faturas do arquivo antigo passaram para o histórico", { n: moved }));
      }
      await reload();
    })();
  }, [reload, toast]);

  // A change right after a quiet spell shows at once; the ones that follow it
  // closely (a batch) are gathered into one, SETTLE_MS later.
  const lastBump = useRef(0);
  const bumpTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(bumpTimer.current), []);
  const changed = useCallback(async () => {
    const wait = lastBump.current + SETTLE_MS - Date.now();
    if (wait > 0) {
      if (!bumpTimer.current) {
        bumpTimer.current = window.setTimeout(() => {
          bumpTimer.current = 0;
          lastBump.current = Date.now();
          setVersion((v) => v + 1);
          void reload();
        }, wait);
      }
      return;
    }
    lastBump.current = Date.now();
    setVersion((v) => v + 1);
    await reload();
  }, [reload]);

  const save = useCallback(async (reading: Reading, photo: string | undefined, quiet: boolean) => {
    try {
      const saved = await api.saveReading(reading, photo);
      await changed();
      if (saved.duplicate && !quiet) toast(t("Esta fatura já estava no histórico: não conta duas vezes."));
      return saved;
    } catch (error) {
      toast(error instanceof Error ? t("Não guardei no histórico: {error}", { error: error.message }) : t("Não guardei no histórico."), "error");
      return null;
    }
  }, [changed, toast]);

  // One queue per reading: an edit made while the first save still waits for its
  // photo goes with it (or after it), never before it, and is never overwritten.
  const queues = useRef(new Map<string, SaveQueue>());
  const keep = useCallback((reading: Reading, photo?: string | Promise<string>, quiet = false) => {
    let queue = queues.current.get(reading.id);
    if (!queue) {
      queue = { tail: Promise.resolve(), latest: reading, waiting: null };
      queues.current.set(reading.id, queue);
    }
    const q = queue;
    q.latest = reading;
    if (photo) q.photo = photo;
    if (q.waiting) return q.waiting;
    const job: Promise<Reading | null> = q.tail.then(async () => {
      const pending = q.photo;
      let image: string | undefined;
      try { image = (await pending) || undefined; } catch { image = undefined; }
      if (q.photo === pending) q.photo = undefined;
      q.waiting = null;
      return save(q.latest, image, quiet);
    });
    q.waiting = job;
    const tail = job.catch(() => null);
    q.tail = tail;
    // Nothing queued after this one: forget the reading.
    void tail.then(() => { if (q.tail === tail && queues.current.get(reading.id) === q) queues.current.delete(reading.id); });
    return job;
  }, [save]);

  const removeOne = useCallback(async (id: string) => {
    try {
      await api.deleteReading(id);
      await changed();
      return true;
    } catch (error) {
      toast(error instanceof Error ? error.message : t("Não consegui apagar."), "error");
      return false;
    }
  }, [changed, toast]);

  // Readings on their way out: "pending" until deleted, then "gone" (kept out of
  // the lists until they are fetched again without it).
  const [leaving, setLeaving] = useState<ReadonlyMap<string, "pending" | "gone">>(() => new Map());
  const mark = useCallback((id: string, state: "pending" | "gone" | null) => setLeaving((shown) => {
    const next = new Map(shown);
    if (state) next.set(id, state); else next.delete(id);
    return next;
  }), []);
  const deleting = useRef(new Map<string, number>());
  useEffect(() => {
    const timers = deleting.current;
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, []);
  const removeLater = useCallback((id: string, ms: number, settle?: () => void) => {
    mark(id, "pending");
    window.clearTimeout(deleting.current.get(id));
    deleting.current.set(id, window.setTimeout(async () => {
      deleting.current.delete(id);
      settle?.();
      // Not deleted (an error, said by removeOne): it comes back.
      mark(id, (await removeOne(id)) ? "gone" : null);
    }, ms));
    return () => {
      const timer = deleting.current.get(id);
      if (timer === undefined) return;
      window.clearTimeout(timer);
      deleting.current.delete(id);
      mark(id, null);
    };
  }, [removeOne, mark]);

  const clear = useCallback(async () => {
    await api.deleteAllReadings();
    await changed();
  }, [changed]);

  const value = useMemo(() => {
    const hidden: ReadonlySet<string> = new Set(leaving.keys());
    const pending = [...leaving.values()].filter((state) => state === "pending").length;
    return {
      recent: hidden.size ? recent.filter((reading) => !hidden.has(reading.id)) : recent,
      total: Math.max(0, total - pending), version,
      keep, remove: removeOne, removeLater, hidden, clear, refresh: changed,
    };
  }, [recent, total, version, keep, removeOne, removeLater, leaving, clear, changed]);
  return <ArchiveContext.Provider value={value}>{children}</ArchiveContext.Provider>;
}

export function useArchive(): ArchiveValue {
  const value = useContext(ArchiveContext);
  if (!value) throw new Error("useArchive outside ArchiveProvider");
  return value;
}
