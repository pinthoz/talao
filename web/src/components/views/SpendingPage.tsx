// Spending: how much, on what, when and where, for a chosen period.
// Every bar opens the history filtered to what it adds up.
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import * as api from "../../lib/api";
import { dayLabel, euro, isoDay, monthLabel } from "../../lib/format";
import { locale, useT } from "../../lib/i18n";
import type { Stats } from "../../lib/types";
import { CategoryIcon, TicketIcon } from "../icons";
import { DateField } from "../DateField";
import { PeriodTicket } from "../Ticket";
import { usePageState, useRouteTitle } from "./usePageState";

type Preset = "month" | "last-month" | "3-months" | "year" | "all" | "custom";
const PRESETS: { value: Preset; label: string }[] = [
  { value: "month", label: "este mês" },
  { value: "last-month", label: "mês passado" },
  { value: "3-months", label: "3 meses" },
  { value: "year", label: "este ano" },
  { value: "all", label: "tudo" },
  { value: "custom", label: "escolher…" },
];

function range(preset: Preset, today = new Date()): [string, string] {
  const y = today.getFullYear();
  const m = today.getMonth();
  switch (preset) {
    case "month": return [isoDay(new Date(y, m, 1)), isoDay(new Date(y, m + 1, 0))];
    case "last-month": return [isoDay(new Date(y, m - 1, 1)), isoDay(new Date(y, m, 0))];
    case "3-months": return [isoDay(new Date(y, m - 2, 1)), isoDay(new Date(y, m + 1, 0))];
    case "year": return [isoDay(new Date(y, 0, 1)), isoDay(new Date(y, 11, 31))];
    default: return ["", ""];
  }
}

/** Every month from the first to the last, with 0 where nothing was spent. */
function fillMonths(rows: Stats["by_month"]): Stats["by_month"] {
  if (!rows.length) return rows;
  const known = new Map(rows.map((row) => [row.month, row]));
  const [fy, fm] = rows[0].month.split("-").map(Number);
  const [ly, lm] = rows[rows.length - 1].month.split("-").map(Number);
  const out: Stats["by_month"] = [];
  for (let y = fy, m = fm; y < ly || (y === ly && m <= lm); m === 12 ? (y += 1, m = 1) : (m += 1)) {
    const key = `${y}-${String(m).padStart(2, "0")}`;
    out.push(known.get(key) ?? { month: key, total: 0, count: 0 });
  }
  return out;
}

// The period and the open month survive a visit to the history (the way back from it).
const KEEP = "talao.spending";
function readSaved(): { preset?: Preset; custom?: [string, string]; openMonth?: string } {
  try { return JSON.parse(sessionStorage.getItem(KEEP) ?? "{}"); } catch { return {}; }
}

const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "0%");
const width = (value: number, max: number) => ({ "--w": `${max ? Math.max(1.5, (value / max) * 100) : 0}%` } as CSSProperties);
/** On a bar, whole euros: 312.40 -> "312 €" (euro() is in Portuguese format too). */
const euroShort = (value: number) => `${Math.round(value).toLocaleString("pt-PT")}\u00a0€`;
/** How crowded the bars are: the stylesheet turns their figures upright when they do not fit. */
const crowding = (n: number) => (n > 12 ? "lots" : n > 6 ? "many" : n > 3 ? "some" : "few");

/**
 * A single month has nothing to compare with, so instead of one lonely bar it
 * is a calendar: each day shaded by what was spent, the dearest one in the
 * stamp's colour, and a few figures beside it. Every day opens the history.
 */
function MonthCalendar({ month, days, onDay }: {
  month: string; days: Stats["by_day"]; onDay: (day: string) => void;
}) {
  const t = useT();
  const [year, m] = month.split("-").map(Number);
  const length = new Date(year, m, 0).getDate();
  const lead = (new Date(year, m - 1, 1).getDay() + 6) % 7;   // Monday first
  const spent = new Map(days.filter((row) => row.day.startsWith(month)).map((row) => [Number(row.day.slice(8, 10)), row]));
  const top = Math.max(0, ...[...spent.values()].map((row) => row.total));
  const best = [...spent.values()].find((row) => row.total === top);
  const sum = [...spent.values()].reduce((acc, row) => acc + row.total, 0);
  const weekdays = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: "narrow" }));
  const cell = (day: number) => {
    const row = spent.get(day);
    if (!row) return <span key={day} className="cal-cell"><b>{day}</b></span>;
    const level = top ? Math.max(.14, row.total / top) : 0;
    const label = `${dayLabel(row.day)}: ${euro(row.total)} · ${t(row.count === 1 ? "{n} fatura" : "{n} faturas", { n: row.count })}`;
    return (
      <button key={day} type="button" className={`cal-cell spent${row.total === top ? " top" : ""}`} onClick={() => onDay(row.day)}
        style={{ "--level": level } as CSSProperties} title={label} aria-label={label}>
        <b>{day}</b><small>{Math.round(row.total)}€</small>
      </button>
    );
  };
  return (
    <div className="month-calendar">
      {/* A group of day buttons (not an ARIA grid: it has no rows or cells to move through). */}
      <div className="cal-grid" role="group" aria-label={monthLabel(month)}>
        {weekdays.map((name, i) => <span key={i} className="cal-head" aria-hidden="true">{name}</span>)}
        {Array.from({ length: lead }, (_, i) => <span key={`lead${i}`} />)}
        {Array.from({ length: length }, (_, i) => cell(i + 1))}
      </div>
      <dl className="cal-facts">
        <div><dt>{t("dia mais caro")}</dt><dd>{best ? <>{Number(best.day.slice(8, 10))} {monthLabel(month, true)}<small>{new Date(year, m - 1, Number(best.day.slice(8, 10))).toLocaleDateString(locale(), { weekday: "long" })} · {euro(best.total)}</small></> : "—"}</dd></div>
        <div><dt>{t("média por dia com compras")}</dt><dd>{spent.size ? euro(sum / spent.size) : "—"}</dd></div>
        <div><dt>{t("dias com compras")}</dt><dd>{spent.size}<small>{t("de {n}", { n: length })}</small></dd></div>
      </dl>
    </div>
  );
}

export function SpendingPage() {
  usePageState();
  const t = useT();
  useRouteTitle(t("Despesas"));
  const navigate = useNavigate();
  const { version } = useArchive();
  const saved = useMemo(readSaved, []);
  const [preset, setPreset] = useState<Preset>(saved.preset ?? "month");
  const [custom, setCustom] = useState<[string, string]>(saved.custom ?? range("3-months"));
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  // While a period's figures are on their way, the old ones stay, dimmed.
  const [loading, setLoading] = useState(true);
  const [from, to] = preset === "custom" ? custom : range(preset);

  useEffect(() => {
    let live = true;
    setLoading(true);
    api.getStats(from, to)
      .then((result) => { if (live) { setStats(result); setError(""); } })
      .catch((failure: Error) => { if (live) setError(failure.message); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [from, to, version]);

  const months = useMemo(() => fillMonths(stats?.by_month ?? []), [stats]);
  const singleMonth = months.length === 1 ? months[0].month : "";
  // With several months, a bar opens its month as a calendar under the chart.
  const [openMonth, setOpenMonth] = useState(saved.openMonth ?? "");
  // A new period closes the open month (not when the page opens with the one it had).
  const lastPeriod = useRef(`${from}|${to}`);
  useEffect(() => {
    if (lastPeriod.current === `${from}|${to}`) return;
    lastPeriod.current = `${from}|${to}`;
    setOpenMonth("");
  }, [from, to]);
  useEffect(() => {
    try { sessionStorage.setItem(KEEP, JSON.stringify({ preset, custom, openMonth })); } catch { /* storage blocked */ }
  }, [preset, custom, openMonth]);
  // An app started before the server returned by_day: add the days up from the invoices.
  const [fallbackDays, setFallbackDays] = useState<Stats["by_day"]>([]);
  const needsDays = Boolean((singleMonth || openMonth) && stats && !stats.by_day);
  useEffect(() => {
    if (!needsDays) return;
    let live = true;
    api.listReadings({ date_from: from, date_to: to }, 2000, 0).then((page) => {
      if (!live) return;
      const table = new Map<string, { total: number; count: number }>();
      page.readings.forEach((reading) => {
        const day = /^\d{4}-\d{2}-\d{2}/.test(reading.fields.date) ? reading.fields.date.slice(0, 10) : reading.when.slice(0, 10);
        const entry = table.get(day) ?? { total: 0, count: 0 };
        entry.total += Number(reading.fields.total.replace(/\./g, "").replace(",", ".")) || 0;
        entry.count += 1;
        table.set(day, entry);
      });
      setFallbackDays([...table].map(([day, value]) => ({ day, ...value })).sort((a, b) => a.day.localeCompare(b.day)));
    }).catch(() => undefined);
    return () => { live = false; };
  }, [needsDays, from, to, version]);
  // More than a year and a half of months does not fit: show years instead.
  const yearly = months.length > 18;
  const columns = useMemo(() => {
    if (!yearly) return months.map((row) => ({ key: row.month, total: row.total, count: row.count }));
    const years = new Map<string, { key: string; total: number; count: number }>();
    months.forEach((row) => {
      const year = row.month.slice(0, 4);
      const entry = years.get(year) ?? { key: year, total: 0, count: 0 };
      entry.total += row.total;
      entry.count += row.count;
      years.set(year, entry);
    });
    return [...years.values()];
  }, [months, yearly]);
  const history = (extra: Record<string, string>) => {
    const params = new URLSearchParams({ ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}), ...extra });
    params.set("from", "despesas");   // the history offers a way back
    try { sessionStorage.setItem("talao.from-spending", "1"); } catch { /* storage blocked */ }   // ...which is one step back, here
    navigate(`/historico?${params}`);
  };
  const columnRange = (key: string): Record<string, string> => {
    const [y, m] = key.split("-").map(Number);
    return m ? { date_from: isoDay(new Date(y, m - 1, 1)), date_to: isoDay(new Date(y, m, 0)) }
      : { date_from: `${y}-01-01`, date_to: `${y}-12-31` };
  };
  const columnLabel = (key: string, short = false) => (key.length === 4 ? key : monthLabel(key, short));
  const columnTip = (row: { key: string; total: number; count: number }) =>
    `${columnLabel(row.key)}: ${euro(row.total)} · ${t(row.count === 1 ? "{n} fatura" : "{n} faturas", { n: row.count })}`;
  const opened = columns.find((row) => row.key === openMonth);

  const maxCategory = Math.max(0, ...(stats?.by_category.map((row) => row.total) ?? []));
  const maxMonth = Math.max(0, ...columns.map((row) => row.total));
  const maxCompany = Math.max(0, ...(stats?.top_companies.map((row) => row.total) ?? []));

  return (
    <main className={`page spending${loading && stats ? " loading" : ""}`} aria-busy={loading}>
      <header className="page-head">
        <h1 tabIndex={-1}>{t("Despesas")}</h1>
        {/* The period as a travel ticket; "all" spans the first to the last invoice. */}
        {from && to ? <PeriodTicket from={from} to={to} />
          : !from && !to && stats?.first_date && stats.last_date ? <PeriodTicket from={stats.first_date} to={stats.last_date} />
          : <p className="page-sub">{from || to ? t("de {from} a {to}", { from: dayLabel(from), to: dayLabel(to) }) : t("todas as faturas")}</p>}
      </header>

      <div className="filters">
        <div className="chips ticket-row" role="radiogroup" aria-label={t("Período")}>
          {PRESETS.map((option) => (
            <button key={option.value} type="button" role="radio" aria-checked={preset === option.value}
              className="ticket quiet chip" onClick={() => setPreset(option.value)}>{t(option.label)}</button>
          ))}
        </div>
        {preset === "custom" && (
          <>
            <span className="field-label">{t("de")} <DateField label={t("de")} value={custom[0]} max={custom[1]} onChange={(value) => setCustom([value, custom[1]])} /></span>
            <span className="field-label">{t("a")} <DateField label={t("a")} value={custom[1]} min={custom[0]} onChange={(value) => setCustom([custom[0], value])} /></span>
          </>
        )}
      </div>

      {error && <p className="err">{error}</p>}
      {!stats && !error && <div className="empty-note spending-wait"><p>{t("a somar as faturas…")}</p></div>}
      {stats && stats.count === 0 && (
        <div className="empty-note"><p>{t("Sem faturas neste período.")} {preset !== "all" && (
          <span className="ticket-row inline">
            <button type="button" className="ticket quiet" onClick={() => setPreset("all")}><TicketIcon name="history" />{t("ver tudo")}</button>
          </span>
        )} · <Link to="/">{t("ler uma fatura →")}</Link></p></div>
      )}
      {stats && stats.count > 0 && (
        <>
          <section className="kpis">
            <div className="kpi hero"><span className="label">{t("gasto")}</span><b>{euro(stats.total)}</b></div>
            <div className="kpi"><span className="label">{t("faturas")}</span><b>{stats.count}</b></div>
            <div className="kpi"><span className="label">{t("média por fatura")}</span><b>{euro(stats.average)}</b></div>
            <div className="kpi"><span className="label">{t("iva pago")}</span><b>{euro(stats.iva)}</b></div>
          </section>

          <div className="panels">
            <section className="panel">
              <h2>{t("por categoria")}</h2>
              <ol className="hbars">
                {stats.by_category.map((row) => (
                  <li key={row.category}>
                    <button type="button" className="hbar" onClick={() => history({ category: row.category })}
                      data-tip={`${t(row.category)}: ${euro(row.total)} · ${t(row.count === 1 ? "{n} fatura" : "{n} faturas", { n: row.count })}`}>
                      <span className="hbar-name"><CategoryIcon name={row.category} />{t(row.category)}</span>
                      <span className="hbar-track"><i style={width(row.total, maxCategory)} /></span>
                      <span className="hbar-value">{euro(row.total)}<small>{pct(row.total, stats.total)}</small></span>
                    </button>
                  </li>
                ))}
              </ol>
            </section>

            {singleMonth ? (
              <section className="panel calendar-panel">
                <h2>{monthLabel(singleMonth)}</h2>
                <MonthCalendar month={singleMonth} days={stats.by_day ?? fallbackDays} onDay={(day) => history({ date_from: day, date_to: day })} />
              </section>
            ) : (
            <section className="panel">
              <h2>{yearly ? t("por ano") : t("por mês")}</h2>
              <div className="vbars" data-crowding={crowding(columns.length)} style={{ "--n": columns.length } as CSSProperties}>
                {columns.map((row) => (
                  <button key={row.key} type="button" className={`vbar${row.total === maxMonth ? " top" : ""}${row.key === openMonth ? " open" : ""}`}
                    aria-expanded={yearly ? undefined : row.key === openMonth}
                    onClick={() => (yearly ? history(columnRange(row.key)) : setOpenMonth(row.key === openMonth ? "" : row.key))}
                    data-tip={columnTip(row)} aria-label={columnTip(row)}>
                    <span className="vbar-value" aria-hidden="true"><span>{euroShort(row.total)}</span></span>
                    <span className="vbar-track"><i style={{ "--h": `${maxMonth ? Math.max(row.total ? 2 : 0, (row.total / maxMonth) * 100) : 0}%` } as CSSProperties} /></span>
                    <span className="vbar-label" aria-hidden="true">{columnLabel(row.key, true)}</span>
                  </button>
                ))}
              </div>
              {openMonth && !yearly && (
                <div className="month-open">
                  <div className="month-open-head">
                    <h3>{monthLabel(openMonth)}{opened && (
                      <small> · {euro(opened.total)} · {t(opened.count === 1 ? "{n} fatura" : "{n} faturas", { n: opened.count })}</small>
                    )}</h3>
                    <span className="ticket-row inline">
                      <button type="button" className="ticket quiet" onClick={() => history(columnRange(openMonth))}><TicketIcon name="history" />{t("ver no histórico")}</button>
                      <button type="button" className="ticket quiet" onClick={() => setOpenMonth("")}><TicketIcon name="close" />{t("fechar")}</button>
                    </span>
                  </div>
                  <MonthCalendar month={openMonth} days={stats.by_day ?? fallbackDays} onDay={(day) => history({ date_from: day, date_to: day })} />
                </div>
              )}
              {!yearly && !openMonth && <p className="muted small bars-hint">{t("clica num mês para o abrir")}</p>}
            </section>
            )}

            <section className="panel">
              <h2>{t("onde gastas mais")}</h2>
              <ol className="hbars">
                {stats.top_companies.map((row) => (
                  <li key={row.company}>
                    <button type="button" className="hbar" onClick={() => history({ q: row.company })}
                      data-tip={`${row.company === "sem emitente" ? t(row.company) : row.company}: ${euro(row.total)} · ${t(row.count === 1 ? "{n} fatura" : "{n} faturas", { n: row.count })}`}>
                      <span className="hbar-name">{row.company === "sem emitente" ? t(row.company) : row.company}</span>
                      <span className="hbar-track"><i style={width(row.total, maxCompany)} /></span>
                      <span className="hbar-value">{euro(row.total)}<small>{row.count}×</small></span>
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </>
      )}
    </main>
  );
}
