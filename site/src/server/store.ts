// The history, per account, in Postgres: the same behaviour as app/store.py
// (the local app's SQLite), so the page works unchanged on both.
//
// One row per reading: the full reading as JSON, a few columns copied out of it
// for searching and sums, a small thumbnail and the upright photo as JPEG.
// Spending by category comes from the item lines when there are any (scaled to
// the receipt's total, which discounts can lower), otherwise from the receipt.
import { createHash } from "node:crypto";
import type { Reading, ReadingsPage, Stats } from "@/lib/types";
import { query, transaction, type Query } from "./db";
import { hiddenSql } from "./hidden";
import { HttpError } from "./http";
import { normalise, searchText } from "./search-text";

const FIELDS = ["company", "nif_seller", "nif_buyer", "invoice_number", "date", "total", "iva_amount", "address"] as const;
export const NO_CATEGORY = "sem categoria";
/** The day a reading counts on. scripts/migrate.mts indexes this same expression (readings_list). */
const DAY = "COALESCE(invoice_date, (read_at AT TIME ZONE 'UTC')::date)";
const SORTS: Record<string, string> = { date: DAY, read_at: "read_at", total: "total_value", company: "company" };

export interface Filters { q?: string; category?: string; date_from?: string; date_to?: string }

/** '93,55' -> 93.55, '1.234,50' -> 1234.5; null when there is no number (as api_v1._amount). */
export function amount(text: unknown): number | null {
  const cleaned = [...String(text ?? "")].filter((char) => /[\d,.-]/.test(char)).join("");
  if (!/\d/.test(cleaned)) return null;
  let number = cleaned;
  if (number.includes(",")) number = number.replace(/\./g, "").replace(",", ".");
  else if ((number.match(/\./g) ?? []).length > 1) number = number.replace(/\./g, "");
  const value = Number(number);
  return Number.isFinite(value) ? Math.round(value * 10_000) / 10_000 : null;
}

/** The invoice date as YYYY-MM-DD when it is a real date (also from DD-MM-YYYY). */
export function isoDate(value: unknown): string | null {
  const text = String(value ?? "").trim();
  const patterns: [RegExp, [number, number, number]][] = [
    [/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/, [0, 1, 2]],
    [/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/, [2, 1, 0]],
  ];
  for (const [pattern, [y, m, d]] of patterns) {
    const match = pattern.exec(text);
    if (!match) continue;
    const parts = match.slice(1).map(Number);
    const date = new Date(Date.UTC(parts[y], parts[m] - 1, parts[d]));
    if (date.getUTCFullYear() !== parts[y] || date.getUTCMonth() !== parts[m] - 1 || date.getUTCDate() !== parts[d]) return null;
    return date.toISOString().slice(0, 10);
  }
  return null;
}

/** A filter day: YYYY-MM-DD and a real calendar date (2024-13-45 is ignored, not a server error). */
const validDay = (value?: string) => (value && /^\d{4}-\d{2}-\d{2}$/.test(value) && isoDate(value) === value ? value : "");

/** A whole number within [min, max]; `fallback` for NaN, Infinity and the like. */
const clampInt = (value: number, min: number, max: number, fallback: number) =>
  Number.isFinite(value) ? Math.min(max, Math.max(min, Math.trunc(value))) : fallback;

/** Serialises one account's writes (batch reads save several at once). */
async function lockAccount(run: Query, userId: string): Promise<void> {
  await run("SELECT pg_advisory_xact_lock(hashtext($1))", [userId]);
}

/** Brings `hidden` up to date for the account (see hidden.ts); inside its transaction. */
async function refreshHidden(run: Query, userId: string): Promise<void> {
  await run(hiddenSql(true), [userId]);
}

// readings.search_text comes with a migration (scripts/migrate.mts). Until it has
// run, saves leave it out and the search works as before; once it is there, this
// instance sees it within a minute (and then stops asking).
const SEARCH_RECHECK_MS = 60_000;
let searchColumn: { ok: boolean; at: number } | null = null;

async function hasSearchText(): Promise<boolean> {
  if (searchColumn && (searchColumn.ok || Date.now() - searchColumn.at < SEARCH_RECHECK_MS)) return searchColumn.ok;
  const [row] = await query<{ ok: boolean }>(
    `SELECT EXISTS (SELECT 1 FROM pg_attribute
                     WHERE attrelid = to_regclass('readings') AND attname = 'search_text' AND NOT attisdropped) AS ok`);
  searchColumn = { ok: Boolean(row?.ok), at: Date.now() };
  return searchColumn.ok;
}

// -- writing -------------------------------------------------------------------------
type Json = Record<string, unknown>;
/** A reading as readings.data keeps it: the thumbnail has its own column. */
type Kept = Omit<Reading, "thumb">;

/** readings.data at most this large (the pages' readings are 1–10 KB), and this many item lines. */
const DATA_LIMIT = 64 * 1024;
const ITEMS_LIMIT = 200;

const isObject = (value: unknown): value is Json => Boolean(value) && typeof value === "object" && !Array.isArray(value);
/** A text field: a string as it is, a number as text, anything else empty. */
const text = (value: unknown) =>
  (typeof value === "string" ? value : typeof value === "number" && Number.isFinite(value) ? String(value) : "");
const flag = (value: unknown) => (typeof value === "boolean" ? value : null);
const finite = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : undefined);

/**
 * The reading as kept: only the keys the pages send (lib/types.ts Reading, less the
 * thumbnail and the server's own flags), each with its type. Anything else in the
 * request is dropped, so an account cannot fill the database with arbitrary JSON.
 */
function cleanReading(incoming: Json, fields: Json, id: string, when: string): Kept {
  if (incoming.items !== undefined && incoming.items !== null && !Array.isArray(incoming.items)) {
    throw new HttpError(400, "Os artigos da fatura têm de ser uma lista.");
  }
  const rawItems = Array.isArray(incoming.items) ? (incoming.items as unknown[]) : null;
  if (rawItems && rawItems.length > ITEMS_LIMIT) throw new HttpError(413, `A fatura tem artigos a mais (máximo ${ITEMS_LIMIT}).`);
  if (rawItems && !rawItems.every(isObject)) throw new HttpError(400, "Cada artigo da fatura tem de ser um objeto.");
  const items = rawItems ? (rawItems as Json[]).map((item) => ({
    description: text(item.description), quantity: text(item.quantity), amount: text(item.amount),
    category: text(item.category), section: text(item.section),
  })) : null;
  const model = isObject(incoming.model) ? incoming.model : {};
  const validity = isObject(incoming.nif_valid) ? incoming.nif_valid : {};
  const check = isObject(incoming.items_check) ? incoming.items_check : null;
  const orientation = isObject(incoming.orientation) ? incoming.orientation : null;
  const seconds = isObject(incoming.seconds) ? incoming.seconds : {};
  const missing = check ? finite(check.missing_amounts) : undefined;
  const orientationSeconds = finite(seconds.orientation);
  const fieldsSeconds = finite(seconds.fields);
  return {
    id,
    when,
    name: text(incoming.name),
    model: { id: text(model.id), name: text(model.name) },
    fields: Object.fromEntries(FIELDS.map((field) => [field, text(fields[field])])) as Reading["fields"],
    nif_valid: { nif_seller: flag(validity.nif_seller), nif_buyer: flag(validity.nif_buyer) },
    items,
    items_check: check ? {
      items_sum: text(check.items_sum), total: text(check.total), matches_total: flag(check.matches_total),
      ...(missing !== undefined ? { missing_amounts: missing } : {}),
    } : null,
    receipt_category: typeof incoming.receipt_category === "string" ? incoming.receipt_category : null,
    rotation: finite(incoming.rotation) ?? 0,
    ...(orientation ? { orientation: typeof orientation.method === "string" ? { method: orientation.method } : {} } : {}),
    seconds: {
      ...(orientationSeconds !== undefined ? { orientation: orientationSeconds } : {}),
      ...(fieldsSeconds !== undefined ? { fields: fieldsSeconds } : {}),
      total: finite(seconds.total) ?? 0,
    },
    ...(typeof incoming.edited === "boolean" ? { edited: incoming.edited } : {}),
  };
}

/** The thumbnails the pages make (lib/image.ts): a small JPEG, PNG or WebP as a data URL. */
const THUMB = /^data:(image\/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})$/;
const THUMB_LIMIT = 100 * 1024; // decoded bytes; the pages' 480 px JPEGs are 20–60 KB

/** What a reading takes in the database (as the storage view counts it). */
const SIZE = "COALESCE(octet_length(photo), 0) + octet_length(thumb) + pg_column_size(data)";

/** Space per account (TALAO_USER_QUOTA_MB, 200 MB by default), in bytes. */
function quotaMb(): number {
  const mb = Number(process.env.TALAO_USER_QUOTA_MB);
  return Number.isFinite(mb) && mb > 0 ? mb : 200;
}

const quotaBytes = () => Math.round(quotaMb() * 1024 * 1024);

export async function save(userId: string, incoming: unknown): Promise<Reading> {
  if (!isObject(incoming)) throw new HttpError(400, "Pedido inválido.");
  const id = String(incoming.id ?? "").trim();
  if (!id || id.length > 200) throw new HttpError(400, "A fatura precisa de um id.");
  if (!isObject(incoming.fields)) throw new HttpError(400, "A fatura precisa dos campos.");

  let photo: Buffer | null = null;
  if (incoming.photo_base64) {
    photo = Buffer.from(String(incoming.photo_base64).split(",").pop() ?? "", "base64");
    if (!photo.length) throw new HttpError(400, "A foto não é base64 válido.");
    if (photo[0] !== 0xff || photo[1] !== 0xd8 || photo[2] !== 0xff) throw new HttpError(415, "A foto guardada tem de ser JPEG.");
  }
  const thumb = String(incoming.thumb ?? "");
  if (thumb) {
    const match = THUMB.exec(thumb);
    if (!match) throw new HttpError(400, "A miniatura tem de ser uma imagem JPEG, PNG ou WebP.");
    if (Buffer.byteLength(match[2], "base64") > THUMB_LIMIT) throw new HttpError(413, "A miniatura é demasiado grande (máximo 100 KB).");
  }
  const readAt = Number.isNaN(Date.parse(String(incoming.when ?? ""))) ? new Date().toISOString() : String(incoming.when);
  const reading = cleanReading(incoming, incoming.fields, id, readAt);
  const f = reading.fields;
  const data = JSON.stringify(reading);
  const dataBytes = Buffer.byteLength(data);
  if (dataBytes > DATA_LIMIT) throw new HttpError(413, "A fatura tem texto a mais para guardar (máximo 64 KB, sem a foto).");
  const withSearch = await hasSearchText();

  // One transaction, one account at a time: the duplicate flag is right even when a
  // batch saves several readings of the same invoice at once.
  const hidden = await transaction(async (run) => {
    await lockAccount(run, userId);
    // Every save counts against the account's space. Past it, only a save that does
    // not grow the account passes: an edit of a reading already kept, with no more
    // text than before (the old and the new JSON both measured as Postgres writes them).
    const [usage] = await run<{ others: string; photo: string; thumb: string; data: string; incoming: string }>(
      `SELECT COALESCE(SUM(${SIZE}) FILTER (WHERE id <> $2), 0) AS others,
              COALESCE(SUM(COALESCE(octet_length(photo), 0)) FILTER (WHERE id = $2), 0) AS photo,
              COALESCE(SUM(octet_length(thumb)) FILTER (WHERE id = $2), 0) AS thumb,
              COALESCE(SUM(octet_length(data::text)) FILTER (WHERE id = $2), 0) AS data,
              octet_length($3::jsonb::text) AS incoming
         FROM readings WHERE user_id = $1`, [userId, id, data]);
    const others = Number(usage.others);
    const before = others + Number(usage.photo) + Number(usage.thumb) + Number(usage.data);
    const needed = others + (photo ? photo.length : Number(usage.photo))
      + (thumb ? Buffer.byteLength(thumb) : Number(usage.thumb)) + Number(usage.incoming);
    if (needed > quotaBytes() && needed > before) {
      throw new HttpError(413, `A tua conta já usa o espaço todo (${quotaMb()} MB). Apaga faturas antigas ou repetidas para guardar mais.`);
    }
    // An edit (no photo, no thumb) keeps the ones it had.
    const search = withSearch ? [", search_text", ", $18", ", search_text = EXCLUDED.search_text"] : ["", "", ""];
    await run(
      `INSERT INTO readings (user_id, id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date,
                             total_value, iva_value, category, edited, data, thumb, photo, photo_key, doc_key${search[0]})
       VALUES ($1, $2, $3, now(), $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17${search[1]})
       ON CONFLICT (user_id, id) DO UPDATE SET
         read_at = EXCLUDED.read_at, updated_at = now(), name = EXCLUDED.name, model_id = EXCLUDED.model_id,
         company = EXCLUDED.company, nif_seller = EXCLUDED.nif_seller, invoice_date = EXCLUDED.invoice_date,
         total_value = EXCLUDED.total_value, iva_value = EXCLUDED.iva_value, category = EXCLUDED.category,
         edited = EXCLUDED.edited, data = EXCLUDED.data,
         thumb = CASE WHEN EXCLUDED.thumb = '' THEN readings.thumb ELSE EXCLUDED.thumb END,
         photo = COALESCE(EXCLUDED.photo, readings.photo),
         photo_key = COALESCE(EXCLUDED.photo_key, readings.photo_key), doc_key = EXCLUDED.doc_key${search[2]}`,
      [userId, id, readAt, reading.name, reading.model.id, f.company, f.nif_seller,
       isoDate(f.date), amount(f.total), amount(f.iva_amount), reading.receipt_category || null, Boolean(reading.edited),
       data, thumb, photo, photo ? createHash("md5").update(photo).digest("hex") : null, docKey(f),
       ...(withSearch ? [searchText(reading)] : [])],
    );
    await refreshHidden(run, userId);
    const [row] = await run<{ hidden: boolean }>("SELECT hidden FROM readings WHERE user_id = $1 AND id = $2", [userId, id]);
    return Boolean(row?.hidden);
  });
  const saved = (await get(userId, id))!;
  if (hidden) saved.duplicate = true; // the same invoice was already in the history
  return saved;
}

/**
 * What makes two readings the same invoice (besides the same photo): the seller's
 * tax ID, the invoice number and the total, when all three were read. Same as
 * _keys in app/store.py, and as the backfill in scripts/migrate.mts.
 */
function docKey(f: Reading["fields"]): string | null {
  const nif = String(f.nif_seller ?? "").replace(/\D/g, "");
  const number = String(f.invoice_number ?? "").replace(/\s+/g, "").toLowerCase();
  const total = amount(f.total);
  return nif && number && total !== null ? `${nif}|${number}|${total.toFixed(2)}` : null;
}

/** Readings the lists leave out because that invoice is already in the history. */
export async function duplicates(userId: string): Promise<number> {
  const [row] = await query<{ n: string }>("SELECT COUNT(*) AS n FROM readings WHERE user_id = $1 AND hidden", [userId]);
  return Number(row.n);
}

export async function removeDuplicates(userId: string): Promise<number> {
  return transaction(async (run) => {
    await lockAccount(run, userId);
    const rows = await run("DELETE FROM readings WHERE user_id = $1 AND hidden RETURNING id", [userId]);
    await refreshHidden(run, userId);
    return rows.length;
  });
}

/** Removing the reading a list showed can bring back one it was hiding. */
export async function remove(userId: string, id: string): Promise<boolean> {
  return transaction(async (run) => {
    await lockAccount(run, userId);
    const rows = await run("DELETE FROM readings WHERE user_id = $1 AND id = $2 RETURNING id", [userId, id]);
    if (rows.length) await refreshHidden(run, userId);
    return rows.length > 0;
  });
}

export async function removeAll(userId: string): Promise<number> {
  const rows = await query("DELETE FROM readings WHERE user_id = $1 RETURNING id", [userId]);
  return rows.length;
}

// -- reading -------------------------------------------------------------------------
/** A reading as the API answers it. `has_thumb`: GET /api/readings/{id}/thumb has an image. */
export type StoredReading = Reading & { has_thumb: boolean };

interface Row { id: string; read_at: Date; updated_at: Date; data: Reading; thumb: string; has_thumb: boolean; has_photo: boolean; [key: string]: unknown }
const FLAGS = "octet_length(thumb) > 0 AS has_thumb, photo IS NOT NULL AS has_photo";
/** One reading, with its thumbnail (a data URL). */
const COLUMNS = `id, read_at, updated_at, data, thumb, ${FLAGS}`;
/** Lists and exports: no thumbnail (a page of them would pass Vercel's 4.5 MB answer limit). */
const LIST_COLUMNS = `id, read_at, updated_at, data, '' AS thumb, ${FLAGS}`;

const toReading = (row: Row): StoredReading => ({
  ...row.data, id: row.id, when: new Date(row.read_at).toISOString(), thumb: row.thumb, has_thumb: row.has_thumb,
  has_photo: row.has_photo, updated_at: new Date(row.updated_at).toISOString(),
});

export async function get(userId: string, id: string): Promise<StoredReading | null> {
  const rows = await query<Row>(`SELECT ${COLUMNS} FROM readings WHERE user_id = $1 AND id = $2`, [userId, id]);
  return rows[0] ? toReading(rows[0]) : null;
}

export async function photo(userId: string, id: string): Promise<Buffer | null> {
  const rows = await query<{ photo: Buffer | null }>("SELECT photo FROM readings WHERE user_id = $1 AND id = $2", [userId, id]);
  return rows[0]?.photo ?? null;
}

export async function thumbImage(userId: string, id: string): Promise<{ type: string; data: Buffer } | null> {
  const rows = await query<{ thumb: string }>("SELECT thumb FROM readings WHERE user_id = $1 AND id = $2", [userId, id]);
  const match = THUMB.exec(rows[0]?.thumb ?? "");
  if (!match) return null;
  const data = Buffer.from(match[2], "base64");
  return data.length ? { type: match[1], data } : null;
}

/** `%text%` for LIKE, with the text's own \ % _ taken literally. */
const contains = (value: string) => `%${value.replace(/[\\%_]/g, "\\$&")}%`;

/**
 * The WHERE of a list. The search looks in search_text (values only, without
 * accents or case; see search-text.ts); a row saved before that column was filled
 * (search_text NULL), or a database not yet migrated, is searched as before.
 */
function where(userId: string, filters: Filters, withSearch: boolean): [string, unknown[]] {
  const clauses = ["user_id = $1", "NOT hidden"];
  const values: unknown[] = [userId];
  const param = (value: unknown) => { values.push(value); return `$${values.length}`; };
  const add = (clause: (n: string) => string, value: unknown) => { clauses.push(clause(param(value))); };
  const q = (filters.q ?? "").trim();
  const before = (n: string) => `(company ILIKE ${n} OR nif_seller ILIKE ${n} OR name ILIKE ${n} OR data::text ILIKE ${n})`;
  const term = withSearch ? normalise(q) : "";
  if (term) {
    const normalised = param(contains(term));
    clauses.push(`(search_text LIKE ${normalised} OR (search_text IS NULL AND ${before(param(contains(q)))}))`);
  } else if (q) add(before, contains(q));
  if (filters.category === NO_CATEGORY) clauses.push("category IS NULL");
  else if (filters.category) add((n) => `category = ${n}`, filters.category);
  if (validDay(filters.date_from)) add((n) => `${DAY} >= ${n}::date`, filters.date_from);
  if (validDay(filters.date_to)) add((n) => `${DAY} <= ${n}::date`, filters.date_to);
  return [` WHERE ${clauses.join(" AND ")}`, values];
}

/** where(), asking whether search_text exists only when there is something to search. */
async function whereFor(userId: string, filters: Filters): Promise<[string, unknown[]]> {
  return where(userId, filters, (filters.q ?? "").trim() ? await hasSearchText() : false);
}

export async function search(userId: string, filters: Filters, sort = "date", order = "desc", limit = 50, offset = 0): Promise<ReadingsPage> {
  const [clause, values] = await whereFor(userId, filters);
  const direction = order === "asc" ? "ASC" : "DESC";
  const column = SORTS[sort] ?? SORTS.date;
  const [summary] = await query<{ total: string; sum: number | null }>(
    `SELECT COUNT(*) AS total, SUM(total_value) AS sum FROM readings${clause}`, values);
  const size = clampInt(limit, 1, 500, 50);
  const skip = clampInt(offset, 0, 2_000_000_000, 0);
  const rows = await query<Row>(
    `SELECT ${LIST_COLUMNS} FROM readings${clause} ORDER BY ${column} ${direction} NULLS LAST, read_at DESC, id
     LIMIT ${size} OFFSET ${skip}`, values);
  return { total: Number(summary.total), sum: Math.round((summary.sum ?? 0) * 100) / 100, readings: rows.map(toReading) };
}

interface SortKey { sql: string; desc: boolean; type: string }
/** The full order of each walk: never two rows at the same place, so no row is skipped or repeated. */
const WALKS: Record<"date" | "read_at", (desc: boolean) => SortKey[]> = {
  date: (desc) => [{ sql: DAY, desc, type: "date" }, { sql: "read_at", desc: true, type: "timestamptz" }, { sql: "id", desc: false, type: "text" }],
  read_at: (desc) => [{ sql: "read_at", desc, type: "timestamptz" }, { sql: "id", desc: false, type: "text" }],
};

/**
 * Every matching reading, `size` at a time (no thumbnails), for exports.
 * Each page starts after the last row of the one before (keyset), not at an
 * offset, so it costs the same however far in it is.
 */
export async function* pages(userId: string, filters: Filters, sort: "date" | "read_at" = "date", order = "asc", size = 250): AsyncGenerator<StoredReading[]> {
  const keys = WALKS[sort](order === "desc");
  const [clause, values] = await whereFor(userId, filters);
  const orderBy = keys.map((key) => `${key.sql} ${key.desc ? "DESC" : "ASC"}`).join(", ");
  // The keys come back as text, so a timestamp keeps its microseconds.
  const keyColumns = keys.map((key, i) => `(${key.sql})::text AS k${i}`).join(", ");
  let last: string[] | null = null;
  for (;;) {
    const params = [...values];
    let after = "";
    if (last) {
      const refs = last.map((value) => { params.push(value); return `$${params.length}::`; });
      const branches = keys.map((key, i) => [
        ...keys.slice(0, i).map((before, j) => `${before.sql} = ${refs[j]}${before.type}`),
        `${key.sql} ${key.desc ? "<" : ">"} ${refs[i]}${key.type}`,
      ].join(" AND "));
      after = ` AND ((${branches.join(") OR (")}))`;
    }
    const rows = await query<Row>(
      `SELECT ${LIST_COLUMNS}, ${keyColumns} FROM readings${clause}${after} ORDER BY ${orderBy} LIMIT ${size}`, params);
    if (rows.length) yield rows.map(toReading);
    if (rows.length < size) return;
    const tail = rows[rows.length - 1];
    last = keys.map((_, i) => String(tail[`k${i}`]));
  }
}

/**
 * The account's space, counted as the quota counts it: every reading it keeps,
 * the repeated ones (hidden from the lists) too. `quota_bytes` is the limit.
 */
export async function storage(userId: string): Promise<{ path: string; bytes: number; readings: number; quota_bytes: number }> {
  const [row] = await query<{ readings: string; bytes: string | null }>(
    `SELECT COUNT(*) AS readings,
            SUM(${SIZE}) AS bytes
       FROM readings WHERE user_id = $1`, [userId]);
  return { path: "", bytes: Number(row.bytes ?? 0), readings: Number(row.readings), quota_bytes: quotaBytes() };
}

// -- spending ------------------------------------------------------------------------
/** A reading's total split by category: by its item lines (scaled to the total) when it has any. */
export function splitByCategory(items: unknown, receiptCategory: string | null | undefined, total: number): [string, number][] {
  const lines = (Array.isArray(items) ? items : [])
    .filter(isObject)
    .map((item) => [text(item.category) || NO_CATEGORY, amount(item.amount) ?? 0] as [string, number])
    .filter(([, value]) => value > 0);
  const lineSum = lines.reduce((sum, [, value]) => sum + value, 0);
  if (lines.length && total > 0) return lines.map(([category, value]) => [category, value * (total / lineSum)]);
  return [[receiptCategory || NO_CATEGORY, total]];
}

/**
 * One row of the spending query. `first` is the place (rn, then the position in
 * the reading's split) where a walk by day, read_at DESC, id first meets the
 * group: groups with the same rounded total keep that order, as they did when
 * this was summed reading by reading.
 */
export interface SpendingRow {
  kind: "all" | "day" | "month" | "company" | "category" | "items";
  key: string | null;
  total: string | number | null;
  n: string | number;
  first: string | number | null;
  iva?: string | number | null;
  first_day?: string | null;
  last_day?: string | null;
  items?: unknown;
}

/** Stats from the spending query's rows (pure, so it can be checked without a database). */
export function spending(rows: SpendingRow[]): Stats {
  type Entry = { total: number; count: number; first: [number, number] };
  const round = (value: number) => Math.round(value * 100) / 100;
  const before = (a: [number, number], b: [number, number]) => a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]);
  const bump = (table: Map<string, Entry>, key: string, value: number, count: number, first: [number, number]) => {
    const entry = table.get(key);
    if (!entry) { table.set(key, { total: value, count, first }); return; }
    entry.total += value;
    entry.count += count;
    if (before(first, entry.first)) entry.first = first;
  };
  const ordered = <K extends string>(table: Map<string, Entry>, key: K) =>
    [...table].sort(([, a], [, b]) => (before(a.first, b.first) ? -1 : before(b.first, a.first) ? 1 : 0))
      .map(([name, entry]) => ({ [key]: name, total: round(entry.total), count: entry.count }) as Record<K, string> & { total: number; count: number });

  let count = 0;
  let total = 0;
  let iva = 0;
  let firstDate: string | null = null;
  let lastDate: string | null = null;
  const byDay: Stats["by_day"] = [];
  const byMonth: Stats["by_month"] = [];
  const byCompany = new Map<string, Entry>();
  const byCategory = new Map<string, Entry>();
  for (const row of rows) {
    const value = Number(row.total ?? 0);
    const n = Number(row.n);
    const rn = Number(row.first ?? 0);
    switch (row.kind) {
      case "all":
        count = n;
        total = value;
        iva = Number(row.iva ?? 0);
        firstDate = row.first_day ?? null;
        lastDate = row.last_day ?? null;
        break;
      case "day": byDay.push({ day: String(row.key), total: round(value), count: n }); break;
      case "month": byMonth.push({ month: String(row.key), total: round(value), count: n }); break;
      case "company": bump(byCompany, String(row.key ?? "").trim() || "sem emitente", value, n, [rn, 0]); break;
      case "category": bump(byCategory, row.key || NO_CATEGORY, value, n, [rn, 0]); break;
      case "items": {
        const split = splitByCategory(row.items, row.key, value);
        split.forEach(([category, part], i) => bump(byCategory, category, part, 0, [rn, i]));
        new Set(split.map(([category]) => category)).forEach((category) => bump(byCategory, category, 0, 1, [rn, split.length]));
        break;
      }
    }
  }
  return {
    count,
    total: round(total),
    iva: round(iva),
    average: count ? round(total / count) : 0,
    first_date: firstDate,
    last_date: lastDate,
    by_category: ordered(byCategory, "category").sort((a, b) => b.total - a.total),
    by_month: byMonth.sort((a, b) => a.month.localeCompare(b.month)),
    by_day: byDay.sort((a, b) => a.day.localeCompare(b.day)),
    top_companies: ordered(byCompany, "company").sort((a, b) => b.total - a.total).slice(0, 10),
  };
}

/**
 * The spending view's sums, in one query: counts and sums per day, month, seller
 * and (for readings without item lines) category are grouped in Postgres; only
 * the readings with item lines send those lines, to be split here. Amounts are
 * summed as numeric, then rounded to cents.
 */
export async function stats(userId: string, dateFrom = "", dateTo = ""): Promise<Stats> {
  const [clause, values] = where(userId, { date_from: dateFrom, date_to: dateTo }, false);
  const noCategory = `$${values.length + 1}`;
  const rows = await query<SpendingRow & Record<string, unknown>>(
    `WITH r AS MATERIALIZED (
       SELECT day, company, category, value, iva, rn, CASE WHEN itemised THEN items END AS items, itemised
         FROM (SELECT ${DAY} AS day, company, category,
                      COALESCE(total_value, 0)::numeric AS value, COALESCE(iva_value, 0)::numeric AS iva,
                      ROW_NUMBER() OVER (ORDER BY ${DAY}, read_at DESC, id) AS rn,
                      data->'items' AS items,
                      COALESCE(jsonb_typeof(data->'items') = 'array' AND data->'items' <> '[]'::jsonb, false) AS itemised
                 FROM readings${clause}) AS chosen)
     SELECT 'all' AS kind, NULL::text AS key, SUM(value) AS total, COUNT(*) AS n, MIN(rn) AS first, SUM(iva) AS iva,
            to_char(MIN(day), 'YYYY-MM-DD') AS first_day, to_char(MAX(day), 'YYYY-MM-DD') AS last_day, NULL::jsonb AS items
       FROM r
     UNION ALL
     SELECT 'day', to_char(day, 'YYYY-MM-DD'), SUM(value), COUNT(*), MIN(rn), NULL, NULL, NULL, NULL FROM r GROUP BY day
     UNION ALL
     SELECT 'month', to_char(day, 'YYYY-MM'), SUM(value), COUNT(*), MIN(rn), NULL, NULL, NULL, NULL FROM r GROUP BY 2
     UNION ALL
     SELECT 'company', company, SUM(value), COUNT(*), MIN(rn), NULL, NULL, NULL, NULL FROM r GROUP BY company
     UNION ALL
     SELECT 'category', COALESCE(category, ${noCategory}), SUM(value), COUNT(*), MIN(rn), NULL, NULL, NULL, NULL
       FROM r WHERE NOT itemised GROUP BY 2
     UNION ALL
     SELECT 'items', category, value, 1, rn, NULL, NULL, NULL, items FROM r WHERE itemised`,
    [...values, NO_CATEGORY]);
  return spending(rows);
}

// -- export ------------------------------------------------------------------------
// Both are streamed (src/app/api/readings/export.*): the first part waits for the
// first page of readings, so a failure there is still an ordinary error answer.
// Neither carries thumbnails or photos.

/** A negative amount ("-1,50") stays a number; any other leading "-" could start a formula. */
const NUMBER = /^-\d[\d.,]*$/;

/**
 * One CSV cell. A text starting with = + - @ (or a tab or CR) is a formula to
 * Excel and LibreOffice, and an invoice's text comes from a photo anyone can
 * make: such cells get a leading ' so they stay text.
 */
export function csvCell(value: unknown): string {
  let text = String(value ?? "");
  if (/^[=+@\t\r]/.test(text) || (text.startsWith("-") && !NUMBER.test(text))) text = `'${text}`;
  return /[";\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

const csvLine = (cells: unknown[]) => cells.map(csvCell).join(";") + "\r\n";

/** Semicolon CSV (Portuguese Excel), one row per reading or per item line. */
export async function* csvExport(userId: string, filters: Filters, withItems = false): AsyncGenerator<string> {
  const head = ["data", "emitente", "nif emitente", "nif cliente", "fatura nº", "total", "iva", "categoria", "ficheiro", "lido em"];
  let text = "﻿" + csvLine([...head, ...(withItems ? ["artigo", "quantidade", "valor", "categoria do artigo"] : [])]);
  for await (const page of pages(userId, filters, "date", "asc")) {
    for (const reading of page) {
      const f: Partial<Reading["fields"]> = isObject(reading.fields) ? reading.fields : {};
      const base = [f.date, f.company, f.nif_seller, f.nif_buyer, f.invoice_number, f.total, f.iva_amount,
        reading.receipt_category ?? "", reading.name ?? "", reading.when];
      // Rows saved before the server checked their shape may hold anything here.
      const items = (Array.isArray(reading.items) ? reading.items : []).filter((item) => isObject(item));
      if (withItems && items.length) items.forEach((item) => { text += csvLine([...base, item.description, item.quantity, item.amount, item.category]); });
      else text += csvLine([...base, ...(withItems ? ["", "", "", ""] : [])]);
    }
    yield text;
    text = "";
  }
  if (text) yield text;
}

/** {"exported_at", "readings"}, laid out as JSON.stringify(…, null, 2) would. */
export async function* jsonExport(userId: string): AsyncGenerator<string> {
  let text = `{\n  "exported_at": ${JSON.stringify(new Date().toISOString())},\n  "readings": [`;
  let first = true;
  for await (const page of pages(userId, {}, "read_at", "asc")) {
    for (const reading of page) {
      const copy: Partial<StoredReading> = { ...reading };
      delete copy.thumb;
      delete copy.has_thumb;
      text += (first ? "\n    " : ",\n    ") + JSON.stringify(copy, null, 2).replace(/\n/g, "\n    ");
      first = false;
    }
    yield text;
    text = "";
  }
  yield text + (first ? "]\n}\n" : "\n  ]\n}\n");
}
