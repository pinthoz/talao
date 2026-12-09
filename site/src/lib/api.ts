// The page's calls to the site (src/app/api). Errors come back as {"error": "<Portuguese text>"}.
import type { HistoryFilters, ReadResult, Reading, ReadingsPage, ServerStatus, Stats, Storage } from "./types";

import { t } from "./i18n";

export class ApiFailure extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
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

/** Vercel takes request bodies up to 4.5 MB: larger photos are re-encoded as JPEG,
 *  at most 2560 px on the long side (the model reads them as well). */
const UPLOAD_LIMIT = 4 * 1024 * 1024;

async function shrink(file: File): Promise<Blob> {
  if (file.size <= UPLOAD_LIMIT) return file;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 2560 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    for (const quality of [0.9, 0.8, 0.7]) {
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
      if (blob && blob.size <= UPLOAD_LIMIT) return blob;
    }
  } catch { /* the browser cannot open it (HEIC outside Safari): send it as it is */ }
  return file;
}

export const extract = async (file: File, items: boolean) => {
  const image = await shrink(file);
  return call<ReadResult>(`/api/extract?items=${items ? 1 : 0}`, {
    method: "POST",
    headers: { "Content-Type": image.type || file.type },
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

