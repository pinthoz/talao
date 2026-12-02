// Short messages at the bottom of the screen ("JSON copiado", "V23b2 pronto").
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

type Toast = (message: string) => void;
const ToastContext = createContext<Toast>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<{ id: number; message: string }[]>([]);
  const toast = useCallback<Toast>((message) => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list, { id, message }]);
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 2300);
  }, []);
  return (
    <ToastContext.Provider value={toast}>
      {children}
      {toasts.map((t) => <div key={t.id} className="toast">{t.message}</div>)}
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
