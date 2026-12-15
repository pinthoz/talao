// Short messages at the bottom of the screen ("JSON copiado", "V23b2 pronto"),
// stacked in one column. Screen readers hear them through two live regions that
// are always on the page: a status politely, an error at once. An error stays
// longer and can be closed (as can one that stays until closed, duration 0); any
// message can carry one button ("desfazer").
// A message stays while the pointer or the focus is on it.
//
//   toast("JSON copiado");
//   toast("Não consegui apagar.", "error");
//   const close = toast("Fatura apagada", { action: { label: t("desfazer"), run: undo } });
import { createContext, useCallback, useContext, useEffect, useState, type FocusEvent, type ReactNode } from "react";
import { useT } from "../lib/i18n";

export interface ToastAction { label: string; run: () => void }
export interface ToastOptions {
  kind?: "error";
  /** One button on the message; pressing it runs this and closes the message. */
  action?: ToastAction;
  /** How long it stays, in ms (2.3 s; 6 s for an error or with an action). 0: until closed. */
  duration?: number;
}
/** Shows a message; the function returned closes it early. */
export type Toast = (message: string, options?: "error" | ToastOptions) => () => void;

const SHORT_MS = 2300;
const LONG_MS = 6000;
/** At most this many at once: the oldest go first. */
const MAX_SHOWN = 4;

interface Note { id: number; message: string; error: boolean; action?: ToastAction; duration: number }

const ToastContext = createContext<Toast>(() => () => {});

let nextId = 0;

function ToastNote({ note, close }: { note: Note; close: (id: number) => void }) {
  const t = useT();
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (held || !note.duration) return undefined;
    const timer = window.setTimeout(() => close(note.id), note.duration);
    return () => window.clearTimeout(timer);
  }, [held, note.duration, note.id, close]);
  const blur = (event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setHeld(false);
  };
  return (
    <div className={`toast${note.error ? " error" : ""}`}
      onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={blur}>
      <span className="toast-text">{note.message}</span>
      {note.action && (
        <button type="button" className="toast-action" onClick={() => { close(note.id); note.action?.run(); }}>{note.action.label}</button>
      )}
      {(note.error || !note.duration) && (
        <button type="button" className="toast-close" aria-label={t("Fechar a mensagem")} title={t("Fechar a mensagem")}
          onClick={() => close(note.id)}>×</button>
      )}
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [notes, setNotes] = useState<Note[]>([]);
  // What the live regions say: the latest message of each kind. `n` changes a
  // trailing space, so the same message twice is heard twice.
  const [polite, setPolite] = useState({ text: "", n: 0 });
  const [urgent, setUrgent] = useState({ text: "", n: 0 });

  const close = useCallback((id: number) => setNotes((list) => list.filter((note) => note.id !== id)), []);

  const toast = useCallback<Toast>((message, options) => {
    const opts: ToastOptions = typeof options === "string" ? { kind: options } : options ?? {};
    const error = opts.kind === "error";
    const id = ++nextId;
    const duration = opts.duration ?? (error || opts.action ? LONG_MS : SHORT_MS);
    setNotes((list) => [...list, { id, message, error, action: opts.action, duration }].slice(-MAX_SHOWN));
    (error ? setUrgent : setPolite)((said) => ({ text: message, n: said.n + 1 }));
    return () => close(id);
  }, [close]);

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="toasts">
        {notes.map((note) => <ToastNote key={note.id} note={note} close={close} />)}
      </div>
      <div className="visually-hidden" role="status" aria-live="polite" aria-atomic="true">
        {polite.text}{polite.n % 2 ? " " : ""}
      </div>
      <div className="visually-hidden" role="alert" aria-live="assertive" aria-atomic="true">
        {urgent.text}{urgent.n % 2 ? " " : ""}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
