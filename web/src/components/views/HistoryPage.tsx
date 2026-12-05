// Every reading kept: search, filter by category and dates, sort, open, export.
// The filters live in the URL (/historico?category=casa&date_from=...), so the
// spending view can link straight to "what made up this bar".
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import * as api from "../../lib/api";
import { dayLabel, euro } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { HistoryFilters, ReadingsPage } from "../../lib/types";
import { CATEGORIES, CategoryIcon, TicketIcon } from "../icons";
import { TicketFace, TotalTicket } from "../Ticket";
import { Spike } from "./Spike";
import { usePageState } from "./usePageState";

const SORTS: { value: string; label: string }[] = [
  { value: "date:desc", label: "data da fatura, recentes primeiro" },
  { value: "date:asc", label: "data da fatura, antigas primeiro" },
  { value: "total:desc", label: "valor, maiores primeiro" },
  { value: "company:asc", label: "emitente, A a Z" },
  { value: "read_at:desc", label: "lidas recentemente" },
];
const PAGE = 50;

export function HistoryPage() {
  usePageState();
  const t = useT();
  const { version } = useArchive();
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState<ReadingsPage | null>(null);
  const [limit, setLimit] = useState(PAGE);
  const [error, setError] = useState("");
  const [search, setSearch] = useState(params.get("q") ?? "");

  const filters = useMemo<HistoryFilters>(() => {
    const [sort, order] = (params.get("sort") ?? "date:desc").split(":");
    return {
      q: params.get("q") ?? "", category: params.get("category") ?? "",
      date_from: params.get("date_from") ?? "", date_to: params.get("date_to") ?? "",
      sort: sort as HistoryFilters["sort"], order: order as HistoryFilters["order"],
    };
  }, [params]);
  const filtered = Boolean(filters.q || filters.category || filters.date_from || filters.date_to);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
    setLimit(PAGE);
  };

  // Search as you type, a moment after the last key.
  useEffect(() => {
    const timer = window.setTimeout(() => { if (search !== (params.get("q") ?? "")) set("q", search); }, 300);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  useEffect(() => {
    let live = true;
    api.listReadings(filters, limit)
      .then((result) => { if (live) { setPage(result); setError(""); } })
      .catch((failure: Error) => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [filters, limit, version]);

  return (
    <main className="page with-spike">
      <div className="history-main">
      <header className="page-head">
        <h1>{t("Histórico")}</h1>
        {page ? <TotalTicket count={page.total} total={euro(page.sum)}
            label={filtered ? t(page.total === 1 ? "encontrada" : "encontradas") : t(page.total === 1 ? "fatura" : "faturas")} />
          : <p className="page-sub">…</p>}
      </header>

      <div className="filters" role="search">
        <input type="search" className="field grow" placeholder={t("procurar emitente, NIF, artigo…")} value={search}
          onChange={(event) => setSearch(event.target.value)} aria-label={t("Procurar")} />
        <select className="field" value={filters.category} onChange={(event) => set("category", event.target.value)} aria-label={t("Categoria")}>
          <option value="">{t("todas as categorias")}</option>
          {CATEGORIES.map((category) => <option key={category} value={category}>{t(category)}</option>)}
          <option value="sem categoria">{t("sem categoria")}</option>
        </select>
        <label className="field-label">{t("de")} <input type="date" className="field" value={filters.date_from} onChange={(event) => set("date_from", event.target.value)} /></label>
        <label className="field-label">{t("a")} <input type="date" className="field" value={filters.date_to} onChange={(event) => set("date_to", event.target.value)} /></label>
        <select className="field" value={`${filters.sort}:${filters.order}`} onChange={(event) => set("sort", event.target.value)} aria-label={t("Ordenar")}>
          {SORTS.map((sort) => <option key={sort.value} value={sort.value}>{t(sort.label)}</option>)}
        </select>
        {filtered && (
          <span className="ticket-row inline">
            <button type="button" className="ticket quiet" onClick={() => { setSearch(""); setParams({}, { replace: true }); }}>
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
      {page && !page.total && (
        <div className="empty-note">
          {filtered ? <p>{t("Nada encontrado com estes filtros.")}</p>
            : <p>{t("Ainda não há faturas no histórico.")} <Link to="/">{t("Lê a primeira →")}</Link></p>}
        </div>
      )}
      {page && page.total > 0 && (
        <ol className="ledger">
          {page.readings.map((reading) => (
            <li key={reading.id}>
              <Link to={`/historico/${encodeURIComponent(reading.id)}`} className="ledger-row">
                <img src={reading.thumb || undefined} alt="" />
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
      {page && page.readings.length < page.total && (
        <div className="ticket-row center">
          <button type="button" className="ticket" onClick={() => setLimit((l) => l + PAGE)}>
            <TicketFace icon="more" kicker={t("faltam {n}", { n: page.total - page.readings.length })}>{t("mostrar mais")}</TicketFace>
          </button>
        </div>
      )}
      </div>
      <Spike />
    </main>
  );
}
