// Every reading kept: search, filter by category and dates, sort, open, export.
// The filters live in the URL (/historico?category=casa&date_from=...), so the
// spending view can link straight to "what made up this bar".
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import * as api from "../../lib/api";
import { dayLabel, euro } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { HistoryFilters, Reading, ReadingsPage } from "../../lib/types";
import { CATEGORIES, CategoryIcon, TicketIcon } from "../icons";
import { DateField } from "../DateField";
import { Select } from "../Select";
import { TicketFace, TotalTicket } from "../Ticket";
import { Spike } from "./Spike";
import { usePageState, useRouteTitle } from "./usePageState";

const SORTS: { value: string; label: string }[] = [
  { value: "date:desc", label: "Data · mais recentes" },
  { value: "date:asc", label: "Data · mais antigas" },
  { value: "total:desc", label: "Valor · maior primeiro" },
  { value: "company:asc", label: "Emitente · A a Z" },
  { value: "read_at:desc", label: "Lidas há pouco" },
];
const PAGE = 50;
const amountOf = (text: string) => Number((text || "").replace(/\./g, "").replace(",", ".")) || 0;

/** Pages fetched while readings were added can overlap: each reading once. */
function unique(readings: Reading[]): Reading[] {
  const seen = new Set<string>();
  return readings.filter((reading) => !seen.has(reading.id) && Boolean(seen.add(reading.id)));
}

export function HistoryPage() {
  usePageState();
  const t = useT();
  useRouteTitle(t("Histórico"));
  const { version, hidden } = useArchive();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  // Opened from the spending page (a day, a category, a month...): a way back to it.
  const fromSpending = params.get("from") === "despesas";
  const [page, setPage] = useState<ReadingsPage | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState(params.get("q") ?? "");
  // The URL as it is now (or as the last change made it, until the router
  // catches up), for changes made from a timer set renders ago.
  const latestParams = useRef(params);
  const seenParams = useRef(params);
  if (seenParams.current !== params) { seenParams.current = params; latestParams.current = params; }
  const latestSetParams = useRef(setParams);
  latestSetParams.current = setParams;

  const filters = useMemo<HistoryFilters>(() => {
    const [sort, order] = (params.get("sort") ?? "date:desc").split(":");
    return {
      q: params.get("q") ?? "", category: params.get("category") ?? "",
      date_from: params.get("date_from") ?? "", date_to: params.get("date_to") ?? "",
      sort: sort as HistoryFilters["sort"], order: order as HistoryFilters["order"],
    };
  }, [params]);
  const filtered = Boolean(filters.q || filters.category || filters.date_from || filters.date_to);

  // Every change starts from the URL as it is now (not as it was when the
  // search timer was set), so a filter picked meanwhile is kept.
  const set = useCallback((key: string, value: string) => {
    const next = new URLSearchParams(latestParams.current);
    if (value) next.set(key, value); else next.delete(key);
    latestParams.current = next;
    latestSetParams.current(next, { replace: true });
  }, []);

  // Search as you type, a moment after the last key.
  useEffect(() => {
    const timer = window.setTimeout(() => { if (search !== (latestParams.current.get("q") ?? "")) set("q", search); }, 300);
    return () => window.clearTimeout(timer);
  }, [search, set]);

  // The list comes PAGE rows at a time. New filters start again from the first
  // page; a change in the history fetches again the pages already shown. Only
  // the answer to the latest request is shown.
  const request = useRef(0);
  const pages = useRef(1);
  const shownFilters = useRef(filters);
  useEffect(() => {
    if (shownFilters.current !== filters) { shownFilters.current = filters; pages.current = 1; }
    const token = ++request.current;
    setLoadingMore(false);
    Promise.all(Array.from({ length: pages.current }, (_, i) => api.listReadings(filters, PAGE, i * PAGE)))
      .then((parts) => {
        if (token !== request.current) return;
        setPage({ ...parts[0], readings: unique(parts.flatMap((part) => part.readings)) });
        setError("");
      })
      .catch((failure: Error) => { if (token === request.current) setError(failure.message); });
  }, [filters, version]);

  // A reading just deleted (its "desfazer" still on offer) is already left out.
  const list = useMemo(() => {
    const out = page && hidden.size ? page.readings.filter((reading) => hidden.has(reading.id)) : [];
    if (!page || !out.length) return page;
    return {
      ...page, readings: page.readings.filter((reading) => !hidden.has(reading.id)), total: page.total - out.length,
      sum: page.sum - out.reduce((sum, reading) => sum + amountOf(reading.fields.total), 0),
    };
  }, [page, hidden]);

  const showMore = () => {
    if (!page || loadingMore) return;
    const token = request.current;
    setLoadingMore(true);
    api.listReadings(filters, PAGE, page.readings.length)
      .then((more) => {
        if (token !== request.current) return;
        pages.current += 1;
        setPage((shown) => shown && { ...more, readings: unique([...shown.readings, ...more.readings]) });
        setError("");
      })
      .catch((failure: Error) => { if (token === request.current) setError(failure.message); })
      .finally(() => { if (token === request.current) setLoadingMore(false); });
  };

  return (
    <main className="page with-spike">
      <div className="history-main">
      {fromSpending && (
        <div className="ticket-row back-row">
          <button type="button" className="ticket quiet" onClick={() => {
            // One step back when this tab came from the spending page; else to it.
            let back = false;
            try {
              back = Boolean(sessionStorage.getItem("talao.from-spending"));
              sessionStorage.removeItem("talao.from-spending");
            } catch { /* storage blocked: go to the page itself */ }
            if (back) navigate(-1); else navigate("/despesas");
          }}>
            <TicketIcon name="back" />{t("voltar às despesas")}
          </button>
        </div>
      )}
      <header className="page-head">
        <h1 tabIndex={-1}>{t("Histórico")}</h1>
        {list ? <TotalTicket count={list.total} total={euro(list.sum)}
            label={filtered ? t(list.total === 1 ? "encontrada" : "encontradas") : t(list.total === 1 ? "fatura" : "faturas")} />
          : <p className="page-sub">…</p>}
      </header>

      <div className="filters" role="search">
        <input type="search" className="field grow" placeholder={t("procurar emitente, NIF, número, artigo…")} value={search}
          onChange={(event) => setSearch(event.target.value)} aria-label={t("Procurar")} />
        <Select title={t("Categoria")} value={filters.category ?? ""} onChange={(value) => set("category", value)} choices={[
          { value: "", label: t("todas as categorias"), icon: <TicketIcon name="all" /> },
          ...CATEGORIES.map((category) => ({ value: category, label: t(category), icon: <CategoryIcon name={category} /> })),
          { value: "sem categoria", label: t("sem categoria"), icon: <TicketIcon name="none" /> },
        ]} />
        <span className="field-label">{t("de")} <DateField label={t("de")} value={filters.date_from ?? ""} max={filters.date_to} onChange={(value) => set("date_from", value)} /></span>
        <span className="field-label">{t("a")} <DateField label={t("a")} value={filters.date_to ?? ""} min={filters.date_from} onChange={(value) => set("date_to", value)} /></span>
        <Select title={t("Ordenar por")} prefix={t("Ordenar:")} icon={<TicketIcon name="sort" />} value={`${filters.sort}:${filters.order}`} onChange={(value) => set("sort", value)}
          choices={SORTS.map((sort) => ({ value: sort.value, label: t(sort.label) }))} />
        {filtered && (
          <span className="ticket-row inline">
            <button type="button" className="ticket quiet" onClick={() => { setSearch(""); setParams(fromSpending ? { from: "despesas" } : {}, { replace: true }); }}>
              <TicketIcon name="close" />{t("limpar filtros")}
            </button>
          </span>
        )}
      </div>

      {/* The same filters as the list: one row per invoice, or one per item line. */}
      <div className="ticket-row history-exports">
        <a className="ticket hot" href={api.exportUrl("csv", filters)}>
          <TicketFace icon="download" kicker={t("uma linha por fatura")}>{t("exportar csv")}</TicketFace>
        </a>
        <a className="ticket" href={api.exportUrl("items", filters)}>
          <TicketFace icon="lines" kicker={t("uma linha por artigo")}>{t("csv com artigos")}</TicketFace>
        </a>
      </div>

      {error && <p className="err">{error}</p>}
      {list && !list.total && (
        <div className="empty-note">
          {filtered ? <p>{t("Nada encontrado com estes filtros.")}</p>
            : <p>{t("Ainda não há faturas no histórico.")} <Link to="/">{t("Lê a primeira →")}</Link></p>}
        </div>
      )}
      {list && list.total > 0 && (
        <ol className="ledger">
          {list.readings.map((reading) => (
            <li key={reading.id}>
              <Link to={`/historico/${encodeURIComponent(reading.id)}`} className="ledger-row">
                <img src={api.thumbSrc(reading)} alt="" loading="lazy" />
                <span className="ledger-date">{reading.fields.date ? dayLabel(reading.fields.date) : t("sem data")}</span>
                <span className="ledger-who">
                  <b>{reading.fields.company || t("sem emitente")}</b>
                  <small>{[reading.fields.invoice_number, reading.fields.nif_seller && t("NIF {nif}", { nif: reading.fields.nif_seller })].filter(Boolean).join(" · ") || reading.name}</small>
                </span>
                <span className="ledger-cat">
                  {reading.receipt_category ? <><CategoryIcon name={reading.receipt_category} />{t(reading.receipt_category)}</> : <span className="muted">—</span>}
                </span>
                <span className="ledger-total">{reading.fields.total ? `${reading.fields.total} €` : "—"}{reading.edited && <i title={t("corrigida à mão")}>✎</i>}</span>
              </Link>
            </li>
          ))}
        </ol>
      )}
      {list && list.readings.length < list.total && (
        <div className="ticket-row center">
          <button type="button" className="ticket" onClick={showMore} disabled={loadingMore} aria-busy={loadingMore}>
            <TicketFace icon="more" kicker={t("faltam {n}", { n: list.total - list.readings.length })}>{t("mostrar mais")}</TicketFace>
          </button>
        </div>
      )}
      </div>
      <Spike readings={list?.readings ?? []} total={list?.total ?? 0} filtered={filtered} loading={!list} />
    </main>
  );
}
