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
  reading: boolean;
  setReading: (on: boolean) => void;
  refresh: () => Promise<void>;
  switchTo: (id: string) => Promise<void>;
}

const ServerContext = createContext<ServerValue | null>(null);

export function ServerProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [appDown, setAppDown] = useState(false);
  const [reading, setReading] = useState(false);
  const readingRef = useRef(false);
  readingRef.current = reading;

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.getStatus());
      setAppDown(false);
    } catch {
      setStatus((s) => s && { ...s, server_running: false, served: null });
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
      toast(error instanceof Error ? error.message : t("Não consegui trocar de modelo."));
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
    () => ({ status, appDown, served, reading, setReading, refresh, switchTo }),
    [status, appDown, served, reading, refresh, switchTo],
  );
  return <ServerContext.Provider value={value}>{children}</ServerContext.Provider>;
}

export function useServer(): ServerValue {
  const value = useContext(ServerContext);
  if (!value) throw new Error("useServer outside ServerProvider");
  return value;
}
