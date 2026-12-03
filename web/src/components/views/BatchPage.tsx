// Reading many photos: drop or pick them; they are read one after another (each
// reading already uses both of llama-server's slots) and kept in the history.
// The queue itself lives in context/Batch.tsx, so it survives opening a reading.
import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useBatch, type JobState } from "../../context/Batch";
import { useServer } from "../../context/Server";
import { euro, seconds } from "../../lib/format";
import { useT } from "../../lib/i18n";
import { CategoryIcon, UploadIcon } from "../icons";
import { usePageState } from "./usePageState";

const STATE_LABEL: Record<JobState, string> = { waiting: "à espera", reading: "a ler…", done: "lida", error: "erro" };
const amountOf = (text: string) => Number((text || "").replace(/\./g, "").replace(",", ".")) || 0;

export function BatchPage() {
  usePageState();
  const t = useT();
  const { status } = useServer();
  const { jobs, running, add, stopAfterThis, resume, clear } = useBatch();

  // Drop anywhere on the page.
  useEffect(() => {
    const over = (event: DragEvent) => event.preventDefault();
    const drop = (event: DragEvent) => { event.preventDefault(); add(event.dataTransfer?.files); };
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragover", over); window.removeEventListener("drop", drop); };
  }, [add]);

  const done = jobs.filter((job) => job.state === "done");
  const failed = jobs.filter((job) => job.state === "error").length;
  const waiting = jobs.filter((job) => job.state === "waiting").length;
  const total = done.reduce((sum, job) => sum + amountOf(job.reading?.fields.total ?? ""), 0);

  return (
    <main className="page batch">
      <header className="page-head">
        <h1>{t("Ler em lote")}</h1>
        <p className="page-sub">{t("Várias fotos de uma vez: são lidas uma a uma e ficam no histórico.")}</p>
      </header>

      <input type="file" id="batchInput" className="visually-hidden" multiple accept="image/jpeg,image/png,image/webp"
        onChange={(event) => { add(event.target.files); event.target.value = ""; }} />
      <label className="batch-drop" htmlFor="batchInput">
        <UploadIcon />
        <span className="blank-title">{t("Larga aqui as fotos")}</span>
        <span className="blank-hint">{t("ou")} <u>{t("escolhe várias")}</u> · {t("JPG, PNG ou WebP")}</span>
      </label>

      {jobs.length > 0 && (
        <>
          <div className="batch-summary">
            <p>
              <b>{done.length}</b> {t("de {n} lidas", { n: jobs.length })}{failed ? <> · <span className="err">{t("{n} com erro", { n: failed })}</span></> : null}
              {done.length > 0 && <> · {t("total")} <b>{euro(total)}</b></>}
            </p>
            <div className="page-tools">
              {running && <button type="button" className="link-button" onClick={stopAfterThis}>{t("parar depois desta")}</button>}
              {!running && waiting > 0 && <button type="button" className="link-button" onClick={resume}>{t("continuar")}</button>}
              {!running && <button type="button" className="link-button" onClick={clear}>{t("limpar a lista")}</button>}
              {done.length > 0 && <Link className="link-button" to="/historico?sort=read_at:desc">{t("ver no histórico")}</Link>}
            </div>
          </div>
          {status && !status.server_running && <p className="err">{t("O servidor do modelo não está a correr: escolhe um modelo no menu de cima.")}</p>}
          <ol className="ledger batch-list">
            {jobs.map((job) => {
              const reading = job.reading;
              const row = (
                <>
                  {reading?.thumb ? <img src={reading.thumb} alt="" /> : <span className="thumb-blank" />}
                  <span className={`job-state ${job.state}`}>{t(STATE_LABEL[job.state])}{job.seconds ? ` · ${seconds(job.seconds)}` : ""}</span>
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
