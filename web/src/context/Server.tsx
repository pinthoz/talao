// The model server: which model is served, switching it, and whether a reading
// is in progress (no switching then). Polled every 6 s while the page is visible.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as api from "../lib/api";
import type { ModelInfo, ServerStatus } from "../lib/types";
import { t } from "../lib/i18n";
import { useToast } from "./Toasts";

interface ServerValue {
  status: ServerStatus | null;
  /** The app itself (FastAPI) does not answer: nothing works until it runs. */
  appDown: boolean;
  served: ModelInfo | undefined;
  /** Some reading is in progress (the reading page's, the batch's...). */
  reading: boolean;
  /** Count one reading in progress until the returned release is called (once). */
  acquireReading: () => () => void;
  refresh: () => Promise<void>;
  switchTo: (id: string) => Promise<void>;
}

const ServerContext = createContext<ServerValue | null>(null);

export function ServerProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [appDown, setAppDown] = useState(false);
  // Every reader holds a count, so one finishing does not clear another's.
  const [readers, setReaders] = useState(0);
  const reading = readers > 0;
  const readingRef = useRef(false);
  readingRef.current = reading;

  const acquireReading = useCallback(() => {
    let held = true;
    setReaders((n) => n + 1);
    return () => {
      if (!held) return;
      held = false;
      setReaders((n) => Math.max(0, n - 1));
    };
  }, []);

  const refresh = useCallback(async () => {
    try {
      const next = await api.getStatus();
      // The same answer as last time: no new object, so nothing re-renders.
      setStatus((s) => (s && JSON.stringify(s) === JSON.stringify(next) ? s : next));
      setAppDown(false);
    } catch {
      setStatus((s) => (!s || (!s.server_running && s.served === null) ? s : { ...s, server_running: false, served: null }));
      setAppDown(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => {
      if (!document.hidden && !readingRef.current) void refresh();
    }, 6000);
    return () => clearInterval(timer);
  }, [refresh]);

  const switchTo = useCallback(async (id: string) => {
    if (!status || id === status.served) return;
    const model = status.models.find((m) => m.id === id);
    if (!model) return;
    setStatus({ ...status, switching: model.name });
    toast(t("a carregar {name}… pode levar um minuto", { name: model.name }));
    try {
      const next = await api.switchModel(id);
      setStatus({ ...next, can_switch: status.can_switch });
      toast(t("{name} pronto", { name: model.name }));
    } catch (error) {
      toast(error instanceof Error ? error.message : t("Não consegui trocar de modelo."), "error");
    }
    await refresh();
  }, [status, refresh, toast]);

  const served = status?.models.find((m) => m.id === status.served);

  // The header's status dot reads body[data-server].
  useEffect(() => {
    document.body.dataset.server = !status ? "" : status.switching ? "switching"
      : status.server_running ? (served ? "up" : "unknown") : "down";
  }, [status, served]);

  const value = useMemo(
    () => ({ status, appDown, served, reading, acquireReading, refresh, switchTo }),
    [status, appDown, served, reading, acquireReading, refresh, switchTo],
  );
  return <ServerContext.Provider value={value}>{children}</ServerContext.Provider>;
}

export function useServer(): ServerValue {
  const value = useContext(ServerContext);
  if (!value) throw new Error("useServer outside ServerProvider");
  return value;
}
