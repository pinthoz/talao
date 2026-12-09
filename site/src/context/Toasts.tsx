// Short messages at the bottom of the screen ("JSON copiado", "V23b2 pronto").
// Screen readers hear them: a status politely, an error at once.
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

type Toast = (message: string, kind?: "error") => void;
const ToastContext = createContext<Toast>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<{ id: number; message: string; error: boolean }[]>([]);
  const toast = useCallback<Toast>((message, kind) => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list, { id, message, error: kind === "error" }]);
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 2300);
  }, []);
  return (
    <ToastContext.Provider value={toast}>
      {children}
      {toasts.map((t) => <div key={t.id} className="toast" role={t.error ? "alert" : "status"}>{t.message}</div>)}
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
