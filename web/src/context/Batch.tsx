// The batch queue, above the pages: its list stays, and it keeps reading, while
// another page is open (a reading from it, the history...). BatchPage shows it,
// and the header shows its progress. The photos live in this page's memory, so
// reloading or closing the tab mid-batch asks first.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import * as api from "../lib/api";
import { ACCEPTED_TYPES, MAX_IMAGE_BYTES } from "../lib/format";
import { t } from "../lib/i18n";
import { asJpeg, maybeHeif } from "../lib/heic";
import { openPhoto } from "../lib/image";
import type { Reading } from "../lib/types";
import { useArchive } from "./Archive";
import { useServer } from "./Server";
import { useSettings } from "./Settings";

// Photos read at the same time. llama-server has 4 slots (scripts/start_llama_server.ps1)
// and a reading uses two (fields and items); 4 in flight keeps them all busy.
// RTX 2060, 16 photos: 5.2 s/photo, against 8.2 one by one.
const AT_ONCE = 4;

export type JobState = "waiting" | "reading" | "done" | "error";
export interface Job { key: string; file: File; state: JobState; reading?: Reading; error?: string; seconds?: number; duplicate?: boolean }

interface BatchValue {
  jobs: Job[];
  running: boolean;
  add: (files: FileList | File[] | null | undefined) => void;
  /** Finish the readings in progress, then stop. */
  stopAfterThis: () => void;
  resume: () => void;
  /** Put the photos that failed back in the queue. */
  retryFailed: () => void;
  clear: () => void;
}

const BatchContext = createContext<BatchValue | null>(null);

export function BatchProvider({ children }: { children: ReactNode }) {
  const { items: withItems } = useSettings();
  const { acquireReading } = useServer();
  const { keep } = useArchive();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [running, setRunning] = useState(false);
  const jobsRef = useRef(jobs);
  jobsRef.current = jobs;
  // Workers reading now; photos added mid-batch top them up to AT_ONCE.
  const active = useRef(0);
  const release = useRef<(() => void) | null>(null);
  const stop = useRef(false);
  // The loop outlives renders: it reads the current settings through this.
  const latest = useRef({ withItems, keep, acquireReading });
  latest.current = { withItems, keep, acquireReading };

  const update = useCallback((key: string, change: Partial<Job>) => {
    jobsRef.current = jobsRef.current.map((job) => (job.key === key ? { ...job, ...change } : job));
    setJobs((list) => list.map((job) => (job.key === key ? { ...job, ...change } : job)));
  }, []);

  const add = useCallback((files: FileList | File[] | null | undefined) => {
    const accepted = [...(files ?? [])].filter((file) => (ACCEPTED_TYPES.includes(file.type) || maybeHeif(file)) && file.size <= MAX_IMAGE_BYTES);
    if (!accepted.length) return;
    setJobs((list) => [...list, ...accepted.map((file, i) => ({ key: `${Date.now()}-${i}-${file.name}`, file, state: "waiting" as JobState }))]);
  }, []);

  // Each worker takes the next waiting photo until the list is done or "stop
  // after these"; update() marks it in jobsRef before any await, so two workers
  // never take the same one.
  const worker = useCallback(async () => {
    active.current += 1;
    if (active.current === 1) { setRunning(true); release.current = latest.current.acquireReading(); }
    try {
      for (;;) {
        const job = jobsRef.current.find((candidate) => candidate.state === "waiting");
        if (!job || stop.current) return;
        update(job.key, { state: "reading", error: undefined });
        const started = performance.now();
        // A HEIC photo becomes a JPEG first; the list keeps showing the original's name.
        const photo = await asJpeg(job.file);
        if (!photo) { update(job.key, { state: "error", error: t("não consegui abrir esta foto HEIC") }); continue; }
        // Decoded once: the upload, the thumbnail and the kept photo come from it.
        const opened = await openPhoto(photo);
        try {
          const result = await api.extract(opened?.upload ?? photo, latest.current.withItems);
          const reading: Reading = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, when: new Date().toISOString(),
            name: job.file.name, thumb: opened ? await opened.thumb(result.rotation) : "", ...result,
          };
          const saved = await latest.current.keep(reading, opened?.photo(result.rotation), true);
          if (!saved) {
            // Read, but not in the history: an error, so it can be tried again.
            update(job.key, { state: "error", error: t("lida, mas não ficou no histórico") });
            continue;
          }
          update(job.key, { state: "done", reading, duplicate: Boolean(saved.duplicate), seconds: (performance.now() - started) / 1000 });
        } catch (error) {
          update(job.key, { state: "error", error: error instanceof Error ? error.message : t("erro") });
          // The model or the app is down: pause instead of failing every photo left.
          if (!(error instanceof api.ApiFailure) || error.status >= 500) stop.current = true;
        } finally {
          opened?.close();
        }
      }
    } finally {
      active.current -= 1;
      if (active.current === 0) { setRunning(false); release.current?.(); release.current = null; }
    }
  }, [update]);

  // Start workers for the photos waiting, up to AT_ONCE in all.
  const pump = useCallback(() => {
    if (stop.current) return;
    const waiting = jobsRef.current.filter((job) => job.state === "waiting").length;
    for (let i = Math.min(AT_ONCE - active.current, waiting); i > 0; i--) void worker();
  }, [worker]);

  // Start as soon as there is something waiting (unless stopped).
  useEffect(() => {
    if (jobs.some((job) => job.state === "waiting")) pump();
  }, [jobs, pump]);

  // Leaving the page would lose the photos not read yet.
  const unfinished = jobs.some((job) => job.state === "waiting" || job.state === "reading");
  useEffect(() => {
    if (!unfinished) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unfinished]);

  const stopAfterThis = useCallback(() => { stop.current = true; }, []);
  const resume = useCallback(() => { stop.current = false; pump(); }, [pump]);
  const retryFailed = useCallback(() => {
    stop.current = false;
    setJobs((list) => list.map((job) => (job.state === "error" ? { ...job, state: "waiting", error: undefined } : job)));
  }, []);
  const clear = useCallback(() => { if (!active.current) setJobs([]); }, []);

  const value = useMemo(() => ({ jobs, running, add, stopAfterThis, resume, retryFailed, clear }),
    [jobs, running, add, stopAfterThis, resume, retryFailed, clear]);
  return <BatchContext.Provider value={value}>{children}</BatchContext.Provider>;
}

export function useBatch(): BatchValue {
  const value = useContext(BatchContext);
  if (!value) throw new Error("useBatch outside BatchProvider");
  return value;
}
