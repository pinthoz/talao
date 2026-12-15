// Reading many photos: drop or pick them; they are read four at a time (the
// queue in context/Batch.tsx says why) and kept in the history.
// The queue itself lives in context/Batch.tsx, so it survives opening a reading.
import { useEffect } from "react";
import { Link } from "@/lib/router";
import { useBatch, type JobState } from "../../context/Batch";
import { useServer } from "../../context/Server";
import { thumbSrc } from "../../lib/api";
import { downloadBatchCsv } from "../../lib/exports";
import { euro, seconds } from "../../lib/format";
import { useT } from "../../lib/i18n";
import { CategoryIcon, TicketIcon, UploadIcon } from "../icons";
import { CouponStrip, TicketFace } from "../Ticket";
import { usePageState, useRouteTitle } from "./usePageState";

const STATE_LABEL: Record<JobState, string> = { waiting: "à espera", reading: "a ler…", done: "lida", error: "erro" };
const amountOf = (text: string) => Number((text || "").replace(/\./g, "").replace(",", ".")) || 0;

export function BatchPage() {
  usePageState();
  const t = useT();
  useRouteTitle(t("Ler em lote"));
  const { status } = useServer();
  const { jobs, running, stopping, paused, add, stopAfterThis, resume, retryFailed, clear } = useBatch();

  // Drop anywhere on the page.
  useEffect(() => {
    const over = (event: DragEvent) => event.preventDefault();
    const drop = (event: DragEvent) => { event.preventDefault(); add(event.dataTransfer?.files); };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragover", over); window.removeEventListener("drop", drop); };
  }, [add]);

  const done = jobs.filter((job) => job.state === "done");
  const repeated = done.filter((job) => job.duplicate).length;
  const failed = jobs.filter((job) => job.state === "error").length;
  const waiting = jobs.filter((job) => job.state === "waiting").length;
  // An invoice that was already in the history is not counted again.
  const total = done.reduce((sum, job) => sum + (job.duplicate ? 0 : amountOf(job.reading?.fields.total ?? "")), 0);
  // Every photo given, in order, read or not (the file says which).
  const csvRows = () => jobs.map((job) => ({ file: job.file.name, state: job.duplicate ? t("repetida") : t(STATE_LABEL[job.state]), reading: job.reading, error: job.error }));
  const itemCount = done.reduce((sum, job) => sum + (job.reading?.items?.length ?? 0), 0);
  const withItems = itemCount > 0;

  return (
    <main className="page batch">
      <header className="page-head">
        <h1 tabIndex={-1}>{t("Ler em lote")}</h1>
        <CouponStrip label={t("Várias fotos de uma vez: são lidas quatro de cada vez e ficam no histórico.")} coupons={[
          { icon: "photos", title: t("várias fotos"), hint: t("de uma vez") },
          { mark: "4×", title: t("quatro a quatro"), hint: t("lidas ao mesmo tempo") },
          { icon: "history", title: t("no histórico"), hint: t("ficam guardadas") },
        ]} />
      </header>

      <input type="file" id="batchInput" className="visually-hidden" multiple accept="image/*,.heic,.heif"
        onChange={(event) => { add(event.target.files); event.target.value = ""; }} />
      <label className="batch-drop" htmlFor="batchInput">
        <UploadIcon />
        <span className="blank-title">{t("Larga aqui as fotos")}</span>
        <span className="blank-hint">{t("ou")} <u>{t("escolhe várias")}</u> · {t("JPG, PNG, WebP ou HEIC")}</span>
      </label>

      {jobs.length > 0 && (
        <>
          <div className="batch-summary">
            <p>
              <b>{done.length}</b> {t("de {n} lidas", { n: jobs.length })}{failed ? <> · <span className="err">{t("{n} com erro", { n: failed })}</span></> : null}{repeated ? <> · {t("{n} já estavam no histórico", { n: repeated })}</> : null}
              {done.length > 0 && <> · {t("total")} <b>{euro(total)}</b></>}
            </p>
          </div>
          {/* Small tickets torn off the slip: the files first, then the queue's controls. */}
          <div className="ticket-row batch-actions">
            {done.length > 0 && (
              <button type="button" className="ticket hot" onClick={() => downloadBatchCsv(csvRows())}
                title={t("Uma linha por foto, com as que ainda não foram lidas ou deram erro")}>
                <TicketFace icon="download" kicker={t("{n} fotos", { n: jobs.length })}>{t("descarregar csv")}</TicketFace>
              </button>
            )}
            {withItems && (
              <button type="button" className="ticket" onClick={() => downloadBatchCsv(csvRows(), true)} title={t("Uma linha por artigo")}>
                <TicketFace icon="lines" kicker={t("{n} artigos", { n: itemCount })}>{t("csv com artigos")}</TicketFace>
              </button>
            )}
            {done.length > 0 && (
              <Link className="ticket" to="/historico?sort=read_at:desc">
                <TicketFace icon="history" kicker={t("{n} guardadas", { n: done.length })}>{t("ver no histórico")}</TicketFace>
              </Link>
            )}
            <span className="batch-controls">
              {/* One button while it stops, so the focus stays on it. */}
              {running && (
                <button type="button" className="ticket quiet" onClick={stopAfterThis} aria-disabled={stopping || undefined}>
                  <TicketIcon name="pause" />{stopping ? t("a parar…") : t("parar depois destas")}
                </button>
              )}
              {!running && waiting > 0 && paused && <span className="batch-paused err">{t("pausado: {error}", { error: paused })}</span>}
              {!running && waiting > 0 && <button type="button" className="ticket quiet" onClick={resume}><TicketIcon name="play" />{t("continuar")}</button>}
              {!running && failed > 0 && <button type="button" className="ticket quiet" onClick={retryFailed}><TicketIcon name="play" />{t("tentar de novo as {n} com erro", { n: failed })}</button>}
              {/* The photos still waiting live only in this page: clearing keeps them. */}
              {!running && (waiting === 0 || done.length > 0) && (
                <button type="button" className="ticket quiet" onClick={clear}
                  title={waiting > 0 ? t("As que ainda não foram lidas ficam na lista") : undefined}>
                  <TicketIcon name="clear" />{waiting > 0 ? t("limpar as lidas") : t("limpar a lista")}
                </button>
              )}
            </span>
          </div>
          {status && !status.server_running && <p className="err">{t("O servidor do modelo não está a correr: liga o computador do modelo e carrega em continuar.")}</p>}
          <ol className="ledger batch-list">
            {jobs.map((job) => {
              const reading = job.reading;
              const row = (
                <>
                  {reading && thumbSrc(reading) ? <img src={thumbSrc(reading)} alt="" /> : <span className="thumb-blank" />}
                  <span className={`job-state ${job.state}`}>{job.duplicate ? t("repetida") : t(STATE_LABEL[job.state])}{job.seconds ? ` · ${seconds(job.seconds)}` : ""}</span>
                  <span className="ledger-who">
                    <b>{reading?.fields.company || job.file.name}</b>
                    <small>{job.error ?? (reading ? job.file.name : `${Math.round(job.file.size / 1024)} KB`)}</small>
                  </span>
                  <span className="ledger-cat">{reading?.receipt_category && <><CategoryIcon name={reading.receipt_category} />{t(reading.receipt_category)}</>}</span>
                  <span className="ledger-total">{reading?.fields.total ? `${reading.fields.total} €` : ""}</span>
                </>
              );
              return (
                <li key={job.key}>
                  {reading ? <Link className="ledger-row" to={`/historico/${encodeURIComponent(reading.id)}`}>{row}</Link>
                    : <div className="ledger-row">{row}</div>}
                </li>
              );
            })}
          </ol>
        </>
      )}
    </main>
  );
}
