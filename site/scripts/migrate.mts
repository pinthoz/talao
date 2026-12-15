// Create (or bring up to date) the database: the account tables (better-auth:
// user, session, account, verification, and rateLimit since the rate limits are
// kept in the database) and talão's own. Safe to run again. Uses DATABASE_URL
// (.env.local or the shell).
//     npm run db:migrate
import { getMigrations } from "better-auth/db/migration";
import pg from "pg";
import { authOptions } from "../src/server/auth-options.ts";
import { hiddenSql } from "../src/server/hidden.ts";
import { searchText } from "../src/server/search-text.ts";

const SCHEMA = `
CREATE TABLE IF NOT EXISTS readings (
    user_id      TEXT NOT NULL REFERENCES "user" (id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    read_at      TIMESTAMPTZ NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    name         TEXT NOT NULL DEFAULT '',
    model_id     TEXT NOT NULL DEFAULT '',
    company      TEXT NOT NULL DEFAULT '',
    nif_seller   TEXT NOT NULL DEFAULT '',
    invoice_date DATE,
    total_value  DOUBLE PRECISION,
    iva_value    DOUBLE PRECISION,
    category     TEXT,
    edited       BOOLEAN NOT NULL DEFAULT false,
    data         JSONB NOT NULL,
    thumb        TEXT NOT NULL DEFAULT '',
    photo        BYTEA,
    PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS readings_user_read_at ON readings (user_id, read_at);

-- The same invoice read twice (the same photo again, or another photo of it) is one
-- invoice: lists, totals and exports leave out the readings marked hidden (all but
-- the one corrected by hand, else the first read). The others stay, so a link to
-- one still opens and "apagar repetidas" can remove them. src/server/store.ts keeps
-- the column up to date; it is filled below with the same query (src/server/hidden.ts).
ALTER TABLE readings ADD COLUMN IF NOT EXISTS photo_key TEXT;
ALTER TABLE readings ADD COLUMN IF NOT EXISTS doc_key TEXT;
UPDATE readings SET photo_key = md5(photo) WHERE photo_key IS NULL AND photo IS NOT NULL;
UPDATE readings SET doc_key =
    regexp_replace(data->'fields'->>'nif_seller', '\\D', '', 'g') || '|' ||
    lower(regexp_replace(data->'fields'->>'invoice_number', '\\s+', '', 'g')) || '|' ||
    round(total_value::numeric, 2)::text
  WHERE doc_key IS NULL AND total_value IS NOT NULL
    AND regexp_replace(COALESCE(data->'fields'->>'nif_seller', ''), '\\D', '', 'g') <> ''
    AND regexp_replace(COALESCE(data->'fields'->>'invoice_number', ''), '\\s+', '', 'g') <> '';
ALTER TABLE readings ADD COLUMN IF NOT EXISTS hidden BOOLEAN NOT NULL DEFAULT false;
-- The lists' order (src/server/store.ts: the day, newest first, then read_at DESC,
-- id), over the readings they show; also the day ranges of the spending view. It
-- replaces the two indexes on the raw invoice_date, which no query uses alone.
CREATE INDEX IF NOT EXISTS readings_list ON readings
    (user_id, (COALESCE(invoice_date, (read_at AT TIME ZONE 'UTC')::date)) DESC NULLS LAST, read_at DESC, id)
    WHERE NOT hidden;
DROP INDEX IF EXISTS readings_user_date;
DROP INDEX IF EXISTS readings_user_hidden_date;
-- What the history search looks in: the values only, without accents or case
-- (src/server/search-text.ts). Filled below for the readings saved before it.
ALTER TABLE readings ADD COLUMN IF NOT EXISTS search_text TEXT;
-- Earlier versions worked this out on every query, in two views.
DROP VIEW IF EXISTS unique_ids;
DROP VIEW IF EXISTS unique_photos;
CREATE TABLE IF NOT EXISTS model_endpoint (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    url        TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
`;

if (!process.env.DATABASE_URL) {
  console.error("DATABASE_URL is not set (put it in .env.local; see .env.example).");
  process.exit(1);
}
const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL });

/**
 * Sets search_text on every reading where it is missing or out of date (a row saved
 * by an earlier version of the site, before or during a deploy), 500 at a time.
 * Running it again after the deploy catches the rows saved in between.
 */
async function fillSearchText(): Promise<number> {
  let changed = 0;
  let last: [string, string] = ["", ""];
  for (;;) {
    const { rows } = await pool.query<{ user_id: string; id: string; name: string; data: unknown; search_text: string | null }>(
      `SELECT user_id, id, name, data, search_text FROM readings
        WHERE (user_id, id) > ($1, $2) ORDER BY user_id, id LIMIT 500`, last);
    if (!rows.length) return changed;
    const updates = rows
      .map((row) => ({ row, text: searchText({ name: row.name, ...(row.data as object) }) }))
      .filter(({ row, text }) => row.search_text !== text);
    if (updates.length) {
      await pool.query(
        `UPDATE readings SET search_text = u.text
           FROM unnest($1::text[], $2::text[], $3::text[]) AS u(user_id, id, text)
          WHERE readings.user_id = u.user_id AND readings.id = u.id`,
        [updates.map(({ row }) => row.user_id), updates.map(({ row }) => row.id), updates.map(({ text }) => text)]);
      changed += updates.length;
    }
    const tail = rows[rows.length - 1];
    last = [tail.user_id, tail.id];
  }
}

try {
  const { toBeCreated, toBeAdded, runMigrations } = await getMigrations(authOptions(pool));
  await runMigrations();
  console.log(`accounts: ${toBeCreated.length} tables created, ${toBeAdded.length} updated`);
  await pool.query(SCHEMA);
  const marked = await pool.query(hiddenSql(false));
  console.log(`readings: ready (${marked.rowCount ?? 0} repeated-invoice flags updated)`);
  console.log(`search: ${await fillSearchText()} readings' search text updated`);
} finally {
  await pool.end();
}
