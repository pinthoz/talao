// The history: every reading is kept by the app (SQLite, on this computer), so
// it is the same in any browser and at any address. Views share it through here:
// the reading page shows the latest, and the history and spending views change
// whenever `version` does.
//
// Readings kept by older versions in this browser's localStorage are moved to
// the app once, the first time it opens.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import * as api from "../lib/api";
import { ARCHIVE_KEY, load, remove } from "../lib/storage";
import type { Reading } from "../lib/types";
import { t } from "../lib/i18n";
import { useToast } from "./Toasts";

const RECENT = 12;

interface ArchiveValue {
  /** The latest readings (for the reading page). */
  recent: Reading[];
  total: number;
  /** Bumped after every change, so views can fetch again. */
  version: number;
  /** Save a new reading (with its photo) or an edit (without). */
  keep: (reading: Reading, photo?: string, quiet?: boolean) => Promise<Reading | null>;
  remove: (id: string) => Promise<boolean>;
  clear: () => Promise<void>;
  /** Fetch again after a change made outside this context (such as removing the repeated). */
  refresh: () => Promise<void>;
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

  const changed = useCallback(async () => {
    setVersion((v) => v + 1);
    await reload();
  }, [reload]);

  const keep = useCallback(async (reading: Reading, photo?: string, quiet = false) => {
    try {
      const saved = await api.saveReading(reading, photo);
      await changed();
      if (saved.duplicate && !quiet) toast(t("Esta fatura já estava no histórico: não conta duas vezes."));
      return saved;
    } catch (error) {
      toast(error instanceof Error ? t("Não guardei no histórico: {error}", { error: error.message }) : t("Não guardei no histórico."));
      return null;
    }
  }, [changed, toast]);

  const removeOne = useCallback(async (id: string) => {
    try {
      await api.deleteReading(id);
      await changed();
      return true;
    } catch (error) {
      toast(error instanceof Error ? error.message : t("Não consegui apagar."));
      return false;
    }
  }, [changed, toast]);

  const clear = useCallback(async () => {
    await api.deleteAllReadings();
    await changed();
  }, [changed]);

  const value = useMemo(() => ({ recent, total, version, keep, remove: removeOne, clear, refresh: changed }),
    [recent, total, version, keep, removeOne, clear, changed]);
  return <ArchiveContext.Provider value={value}>{children}</ArchiveContext.Provider>;
}

export function useArchive(): ArchiveValue {
  const value = useContext(ArchiveContext);
  if (!value) throw new Error("useArchive outside ArchiveProvider");
  return value;
}
