// Reading many photos: drop or pick them, they are read one after another (each
// reading already uses both of llama-server's slots) and kept in the history.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import * as api from "../../lib/api";
import { ACCEPTED_TYPES, MAX_IMAGE_BYTES, euro, seconds } from "../../lib/format";
import { makePhoto, makeThumb } from "../../lib/image";
import { useT } from "../../lib/i18n";
import type { Reading } from "../../lib/types";
import { CategoryIcon, UploadIcon } from "../icons";
import { usePageState } from "./usePageState";

type JobState = "waiting" | "reading" | "done" | "error";
interface Job { key: string; file: File; state: JobState; reading?: Reading; error?: string; seconds?: number }

const STATE_LABEL: Record<JobState, string> = { waiting: "à espera", reading: "a ler…", done: "lida", error: "erro" };
const amountOf = (text: string) => Number((text || "").replace(/\./g, "").replace(",", ".")) || 0;

export function BatchPage() {
  usePageState();
  const t = useT();
  const { items: withItems } = useSettings();
  const { status, setReading } = useServer();
  const { keep } = useArchive();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [running, setRunning] = useState(false);
  const stop = useRef(false);
  const jobsRef = useRef(jobs);
  jobsRef.current = jobs;

  const add = useCallback((files: FileList | File[] | null | undefined) => {
    const accepted = [...(files ?? [])].filter((file) => ACCEPTED_TYPES.includes(file.type) && file.size <= MAX_IMAGE_BYTES);
    if (!accepted.length) return;
    setJobs((list) => [...list, ...accepted.map((file, i) => ({ key: `${Date.now()}-${i}-${file.name}`, file, state: "waiting" as JobState }))]);
  }, []);

  const update = (key: string, change: Partial<Job>) =>
    setJobs((list) => list.map((job) => (job.key === key ? { ...job, ...change } : job)));

  // One at a time, until the list is done or "parar".
  const run = useCallback(async () => {
    if (running) return;
    setRunning(true);
    setReading(true);
    stop.current = false;
    try {
      for (;;) {
        const job = jobsRef.current.find((candidate) => candidate.state === "waiting");
        if (!job || stop.current) break;
        update(job.key, { state: "reading" });
        const started = performance.now();
        try {
          const result = await api.extract(job.file, withItems);
          const reading: Reading = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, when: new Date().toISOString(),
            name: job.file.name, thumb: await makeThumb(job.file, result.rotation), ...result,
          };
          await keep(reading, (await makePhoto(job.file, result.rotation)) || undefined);
          update(job.key, { state: "done", reading, seconds: (performance.now() - started) / 1000 });
        } catch (error) {
          update(job.key, { state: "error", error: error instanceof Error ? error.message : t("erro") });
        }
      }
    } finally {
      setRunning(false);
      setReading(false);
    }
  }, [running, withItems, keep, setReading, t]);

  // Start as soon as there is something waiting.
  useEffect(() => {
    if (!running && !stop.current && jobs.some((job) => job.state === "waiting")) void run();
  }, [jobs, running, run]);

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
              {running && <button type="button" className="link-button" onClick={() => { stop.current = true; }}>{t("parar depois desta")}</button>}
              {!running && waiting > 0 && <button type="button" className="link-button" onClick={() => { stop.current = false; void run(); }}>{t("continuar")}</button>}
              {!running && <button type="button" className="link-button" onClick={() => setJobs([])}>{t("limpar a lista")}</button>}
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
