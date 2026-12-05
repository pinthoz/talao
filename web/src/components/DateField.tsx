// A date, picked on a tear-off calendar leaf instead of the browser's own picker:
// a button with the day, which opens the month (orange band with the binding
// holes, the days, "hoje" and "limpar"). The value is YYYY-MM-DD, "" for none,
// as an <input type="date"> gives. Arrow keys move by day and week, PageUp and
// PageDown by month, Enter picks, Escape closes.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { dayLabel, isoDay } from "../lib/format";
import { locale, useT } from "../lib/i18n";
import { TicketIcon } from "./icons";

const parse = (iso: string): Date | null => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return match ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])) : null;
};
const firstOf = (date: Date) => new Date(date.getFullYear(), date.getMonth(), 1);
const plus = (date: Date, days: number) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

export function DateField({ label, value, onChange, min = "", max = "" }: {
  label: string; value: string; onChange: (iso: string) => void; min?: string; max?: string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState(() => firstOf(parse(value) ?? new Date()));
  const [cursor, setCursor] = useState(() => value || isoDay(new Date()));
  // The year, clicked: twelve years to choose from, starting at `base`.
  const [years, setYears] = useState(false);
  const [base, setBase] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const focusing = useRef(false);
  const today = isoDay(new Date());

  const show = () => {
    const start = parse(value) ?? new Date();
    setView(firstOf(start));
    setCursor(isoDay(start));
    setYears(false);
    focusing.current = true;
    setOpen(true);
  };
  const close = (back = false) => { setOpen(false); if (back) button.current?.focus(); };
  const pick = (iso: string) => { onChange(iso); close(true); };

  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  // The day under the cursor takes the focus (when the keys or the opening asked for it).
  useEffect(() => {
    if (!open || !focusing.current) return;
    focusing.current = false;
    root.current?.querySelector<HTMLButtonElement>(`[data-day="${cursor}"]`)?.focus();
  }, [open, cursor, view]);

  const move = (to: Date) => {
    setCursor(isoDay(to));
    setView(firstOf(to));
    focusing.current = true;
  };
  const onKeys = (event: KeyboardEvent) => {
    if (event.key === "Escape") { event.stopPropagation(); if (years) setYears(false); else close(true); return; }
    const at = parse(cursor);
    if (!at || !(event.target as HTMLElement).dataset.day) return;
    const keys: Record<string, Date> = {
      ArrowLeft: plus(at, -1), ArrowRight: plus(at, 1), ArrowUp: plus(at, -7), ArrowDown: plus(at, 7),
      PageUp: new Date(at.getFullYear(), at.getMonth() - 1, at.getDate()), PageDown: new Date(at.getFullYear(), at.getMonth() + 1, at.getDate()),
    };
    if (keys[event.key]) { event.preventDefault(); move(keys[event.key]); }
  };

  const year = view.getFullYear();
  const month = view.getMonth();
  const length = new Date(year, month + 1, 0).getDate();
  const lead = (view.getDay() + 6) % 7; // Monday first
  const weekdays = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: "narrow" }));
  const step = (months: number) => setView(new Date(year, month + months, 1));
  const toggleYears = () => { setBase(year - 5); setYears((on) => !on); };
  const pickYear = (chosen: number) => {
    const first = new Date(chosen, month, 1);
    setView(first);
    setCursor(isoDay(first));
    setYears(false);
    focusing.current = true;
  };
  const monthName = new Date(year, month, 1).toLocaleDateString(locale(), { month: "long" });
  const minYear = min ? Number(min.slice(0, 4)) : -Infinity;
  const maxYear = max ? Number(max.slice(0, 4)) : Infinity;

  // The chosen year takes the focus when the years open.
  useEffect(() => {
    if (open && years) root.current?.querySelector<HTMLButtonElement>(`[data-year="${year}"]`)?.focus();
  }, [open, years]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="date-field" ref={root} onKeyDown={onKeys}>
      <button ref={button} type="button" className={`field date-button${value ? " set" : ""}`} aria-haspopup="dialog" aria-expanded={open}
        aria-label={`${label}: ${value ? dayLabel(value) : t("sem data")}`} onClick={() => (open ? close() : show())}>
        <svg className="date-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5.5" width="16" height="14" rx="1.5" /><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4" /></svg>
        <span>{value ? dayLabel(value) : t("escolher")}</span>
      </button>
      {open && (
        <div className="date-pop" role="dialog" aria-label={label}>
          <div className="date-band">
            <i /><i />
            <button type="button" onClick={() => (years ? setBase(base - 12) : step(-12))} aria-label={years ? t("anos anteriores") : t("ano anterior")}>«</button>
            <button type="button" onClick={() => step(-1)} disabled={years} aria-label={t("mês anterior")}>‹</button>
            <b>{years ? `${base} – ${base + 11}` : <>{monthName} </>}
              {!years && <button type="button" className="date-year" onClick={toggleYears} aria-label={t("escolher o ano")} title={t("escolher o ano")}>{year}</button>}
              {years && <button type="button" className="date-year" onClick={toggleYears} aria-label={t("voltar aos dias")} title={t("voltar aos dias")}>{t("dias")}</button>}
            </b>
            <button type="button" onClick={() => step(1)} disabled={years} aria-label={t("mês seguinte")}>›</button>
            <button type="button" onClick={() => (years ? setBase(base + 12) : step(12))} aria-label={years ? t("anos seguintes") : t("ano seguinte")}>»</button>
          </div>
          {years ? (
            <div className="date-years" role="listbox" aria-label={t("escolher o ano")}>
              {Array.from({ length: 12 }, (_, i) => base + i).map((y) => {
                const off = y < minYear || y > maxYear;
                return (
                  <button key={y} type="button" data-year={y} role="option" aria-selected={y === year} aria-disabled={off ? true : undefined}
                    className={`date-yearcell${y === year ? " sel" : ""}${y === new Date().getFullYear() ? " today" : ""}${off ? " off" : ""}`}
                    onClick={() => { if (!off) pickYear(y); }}>{y}</button>
                );
              })}
            </div>
          ) : (
          <div className="date-grid" role="grid">
            {weekdays.map((name, i) => <span key={i} className="date-head">{name}</span>)}
            {Array.from({ length: lead }, (_, i) => <span key={`lead${i}`} />)}
            {Array.from({ length: length }, (_, i) => {
              const iso = isoDay(new Date(year, month, i + 1));
              const off = (min && iso < min) || (max && iso > max);
              return (
                <button key={iso} type="button" data-day={iso} tabIndex={iso === cursor ? 0 : -1} aria-disabled={off ? true : undefined}
                  aria-pressed={iso === value} className={`date-day${iso === value ? " sel" : ""}${iso === today ? " today" : ""}${off ? " off" : ""}`}
                  onClick={() => { if (!off) pick(iso); }}>{i + 1}</button>
              );
            })}
          </div>
          )}
          <div className="date-foot ticket-row">
            <button type="button" className="ticket quiet" onClick={() => pick(today)}><TicketIcon name="history" />{t("hoje")}</button>
            {value && <button type="button" className="ticket quiet" onClick={() => pick("")}><TicketIcon name="close" />{t("limpar")}</button>}
          </div>
        </div>
      )}
    </div>
  );
}
