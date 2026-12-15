// The page's calls to the site (src/app/api). Errors come back as {"error": "<Portuguese text>"}.
import type { HistoryFilters, ReadResult, Reading, ReadingsPage, ServerStatus, Stats, Storage } from "./types";

import { t } from "./i18n";

export class ApiFailure extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    // The network itself failed ("Failed to fetch", "Load failed"): no answer at all.
    throw new ApiFailure(t("Sem ligação. Verifica a internet e tenta outra vez."), 0);
  }
  let payload: unknown = null;
  try { payload = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) {
    const message = (payload as { error?: unknown } | null)?.error;
    throw new ApiFailure(typeof message === "string" ? t(message) : t("Erro {status}", { status: response.status }), response.status);
  }
  return payload as T;
}

export const getStatus = () => call<ServerStatus>("/api/status");

export const switchModel = (id: string) =>
  call<ServerStatus>("/api/model", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });

/** Vercel takes request bodies up to 4.5 MB. Larger photos are re-encoded as JPEG,
 *  at most 2560 px on the long side, before they get here (lib/image.ts); one still
 *  larger is one the browser could not open (HEIC outside Safari), and would only
 *  come back as "Erro 413". */
const BODY_LIMIT = 4.5 * 1000 * 1000;

/** Read a photo: the file, or the smaller JPEG lib/image.ts made of a large one. */
export const extract = async (image: Blob, items: boolean) => {
  if (image.size > BODY_LIMIT) {
    throw new ApiFailure(t("Esta foto é grande demais e o browser não a consegue reduzir (HEIC). Converte-a para JPG."), 413);
  }
  return call<ReadResult>(`/api/extract?items=${items ? 1 : 0}`, {
    method: "POST",
    headers: { "Content-Type": image.type || "image/jpeg" },
    body: image,
  });
};

// -- the history (kept by the app, in SQLite) ---------------------------------------
const query = (params: Record<string, string | number | undefined>) => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => { if (value !== undefined && value !== "") search.set(key, String(value)); });
  const text = search.toString();
  return text ? `?${text}` : "";
};

export const listReadings = (filters: HistoryFilters = {}, limit = 50, offset = 0) =>
  call<ReadingsPage>(`/api/readings${query({ ...filters, limit, offset })}`);

export const getReading = (id: string) => call<Reading>(`/api/readings/${encodeURIComponent(id)}`);

export const photoUrl = (id: string) => `/api/readings/${encodeURIComponent(id)}/photo`;

export const thumbUrl = (id: string) => `/api/readings/${encodeURIComponent(id)}/thumb`;

/** A reading's thumbnail: the lists carry only has_thumb (the image is fetched, and
 *  cached, by URL); a reading made on this page still has its own. */
export const thumbSrc = (reading: Reading) =>
  reading.thumb || (reading.has_thumb ? thumbUrl(reading.id) : undefined);

/** Save (or update) a reading; photo is a JPEG data URL, sent once with a new reading. */
export const saveReading = (reading: Reading, photo?: string) =>
  call<Reading>("/api/readings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...reading, ...(photo ? { photo_base64: photo } : {}) }),
  });

export const deleteReading = (id: string) =>
  call<{ deleted: number }>(`/api/readings/${encodeURIComponent(id)}`, { method: "DELETE" });

/** Readings the lists leave out because the same invoice is already there. */
export const getDuplicates = () => call<{ count: number }>("/api/readings/duplicates");
export const deleteDuplicates = () => call<{ deleted: number }>("/api/readings/duplicates?confirm=1", { method: "DELETE" });

export const deleteAllReadings = () => call<{ deleted: number }>("/api/readings?confirm=1", { method: "DELETE" });

export const exportUrl = (kind: "csv" | "items" | "json", filters: HistoryFilters = {}) =>
  kind === "json" ? "/api/readings/export.json"
    : `/api/readings/export.csv${query({ ...filters, sort: undefined, order: undefined, items: kind === "items" ? 1 : undefined })}`;

export const getStats = (dateFrom = "", dateTo = "") =>
  call<Stats>(`/api/stats${query({ date_from: dateFrom, date_to: dateTo })}`);

export const getStorage = () => call<Storage>("/api/storage");

