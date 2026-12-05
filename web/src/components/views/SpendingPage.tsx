// Spending: how much, on what, when and where, for a chosen period.
// Every bar opens the history filtered to what it adds up.
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import * as api from "../../lib/api";
import { dayLabel, euro, isoDay, monthLabel } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { Stats } from "../../lib/types";
import { CategoryIcon, TicketIcon } from "../icons";
import { usePageState } from "./usePageState";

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

const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "0%");
const width = (value: number, max: number) => ({ "--w": `${max ? Math.max(1.5, (value / max) * 100) : 0}%` } as CSSProperties);

export function SpendingPage() {
  usePageState();
  const t = useT();
  const navigate = useNavigate();
  const { version } = useArchive();
  const [preset, setPreset] = useState<Preset>("month");
  const [custom, setCustom] = useState<[string, string]>(() => range("3-months"));
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  const [from, to] = preset === "custom" ? custom : range(preset);

  useEffect(() => {
    let live = true;
    api.getStats(from, to)
      .then((result) => { if (live) { setStats(result); setError(""); } })
      .catch((failure: Error) => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [from, to, version]);

  const months = useMemo(() => fillMonths(stats?.by_month ?? []), [stats]);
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
    navigate(`/historico?${params}`);
  };
  const columnRange = (key: string): Record<string, string> => {
    const [y, m] = key.split("-").map(Number);
    return m ? { date_from: isoDay(new Date(y, m - 1, 1)), date_to: isoDay(new Date(y, m, 0)) }
      : { date_from: `${y}-01-01`, date_to: `${y}-12-31` };
  };
  const columnLabel = (key: string, short = false) => (key.length === 4 ? key : monthLabel(key, short));

  const maxCategory = Math.max(0, ...(stats?.by_category.map((row) => row.total) ?? []));
  const maxMonth = Math.max(0, ...columns.map((row) => row.total));
  const maxCompany = Math.max(0, ...(stats?.top_companies.map((row) => row.total) ?? []));

  return (
    <main className="page spending">
      <header className="page-head">
        <h1>{t("Despesas")}</h1>
        <p className="page-sub">{from || to ? t("de {from} a {to}", { from: dayLabel(from), to: dayLabel(to) }) : stats?.first_date ? t("de {from} a {to}", { from: dayLabel(stats.first_date), to: dayLabel(stats.last_date ?? "") }) : t("todas as faturas")}</p>
      </header>

      <div className="filters">
        <div className="chips" role="radiogroup" aria-label={t("Período")}>
          {PRESETS.map((option) => (
            <button key={option.value} type="button" role="radio" aria-checked={preset === option.value}
              className="chip" onClick={() => setPreset(option.value)}>{t(option.label)}</button>
          ))}
        </div>
        {preset === "custom" && (
          <>
            <label className="field-label">{t("de")} <input type="date" className="field" value={custom[0]} onChange={(event) => setCustom([event.target.value, custom[1]])} /></label>
            <label className="field-label">{t("a")} <input type="date" className="field" value={custom[1]} onChange={(event) => setCustom([custom[0], event.target.value])} /></label>
          </>
        )}
      </div>

      {error && <p className="err">{error}</p>}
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

            <section className="panel">
              <h2>{yearly ? t("por ano") : t("por mês")}</h2>
              <div className="vbars" style={{ "--n": columns.length } as CSSProperties}>
                {columns.map((row) => (
                  <button key={row.key} type="button" className={`vbar${row.total === maxMonth ? " top" : ""}`}
                    onClick={() => history(columnRange(row.key))}
                    data-tip={`${columnLabel(row.key)}: ${euro(row.total)} · ${t(row.count === 1 ? "{n} fatura" : "{n} faturas", { n: row.count })}`}>
                    <span className="vbar-value">{row.total === maxMonth ? euro(row.total) : ""}</span>
                    <span className="vbar-track"><i style={{ "--h": `${maxMonth ? Math.max(row.total ? 2 : 0, (row.total / maxMonth) * 100) : 0}%` } as CSSProperties} /></span>
                    <span className="vbar-label">{columnLabel(row.key, true)}</span>
                  </button>
                ))}
              </div>
            </section>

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
