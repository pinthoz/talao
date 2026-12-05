// A list to choose from, in the app's paper instead of the browser's own menu: a
// button with the choice, which opens a strip of receipt paper (torn at the foot,
// as the date leaf) with one line per option, the chosen one marked with a
// stamp. Up and Down, Home and End move, Enter picks, Escape closes.
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { TicketIcon } from "./icons";

export interface Choice { value: string; label: string; icon?: ReactNode }

export function Select({ title, value, choices, onChange, prefix, icon }: {
  title: string; value: string; choices: Choice[]; onChange: (value: string) => void; prefix?: string; icon?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const focusing = useRef(false);
  const current = choices.find((choice) => choice.value === value) ?? choices[0];

  const show = () => { setAt(Math.max(0, choices.findIndex((choice) => choice.value === value))); focusing.current = true; setOpen(true); };
  const close = (back = false) => { setOpen(false); if (back) button.current?.focus(); };
  const pick = (choice: Choice) => { onChange(choice.value); close(true); };

  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  useEffect(() => {
    if (!open || !focusing.current) return;
    focusing.current = false;
    root.current?.querySelectorAll<HTMLButtonElement>("[role=option]")[at]?.focus();
  }, [open, at]);

  const onKeys = (event: KeyboardEvent) => {
    if (event.key === "Escape") { event.stopPropagation(); close(true); return; }
    if (event.key === "Tab") { setOpen(false); return; }
    if (!open) return;
    const to: Record<string, number> = {
      ArrowDown: Math.min(choices.length - 1, at + 1), ArrowUp: Math.max(0, at - 1), Home: 0, End: choices.length - 1,
    };
    if (event.key in to) { event.preventDefault(); focusing.current = true; setAt(to[event.key]); }
  };

  return (
    <div className="select" ref={root} onKeyDown={onKeys}>
      <button ref={button} type="button" className="field select-button" aria-haspopup="listbox" aria-expanded={open}
        aria-label={`${title}: ${current?.label ?? ""}`}
        onClick={() => (open ? close() : show())}
        onKeyDown={(event) => { if (!open && event.key === "ArrowDown") { event.preventDefault(); show(); } }}>
        {(current?.icon ?? icon) && <span className="select-icon">{current?.icon ?? icon}</span>}
        {prefix && <span className="select-prefix">{prefix}</span>}
        <span className="select-value">{current?.label}</span>
        <svg className="select-chevron" viewBox="0 0 12 8" aria-hidden="true"><path d="M1.5 1.5 6 6l4.5-4.5" /></svg>
      </button>
      {open && (
        <div className="select-pop" role="dialog" aria-label={title}>
          <p className="select-title"><span>{title}</span></p>
          <ul className="select-list" role="listbox" aria-label={title}>
            {choices.map((choice, index) => (
              <li key={choice.value} role="presentation">
                <button type="button" role="option" aria-selected={choice.value === value} tabIndex={index === at ? 0 : -1}
                  className={`select-option${choice.value === value ? " sel" : ""}`} onClick={() => pick(choice)}>
                  {choice.icon && <span className="select-icon">{choice.icon}</span>}
                  <span className="select-label">{choice.label}</span>
                  {choice.value === value && <span className="select-stamp" aria-hidden="true"><TicketIcon name="check" /></span>}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
