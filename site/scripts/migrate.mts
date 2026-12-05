// Create (or bring up to date) the database: the account tables (better-auth)
// and talão's own. Safe to run again. Uses DATABASE_URL (.env.local or the shell).
//     npm run db:migrate
import { getMigrations } from "better-auth/db/migration";
import pg from "pg";
import { authOptions } from "../src/server/auth-options.ts";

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
CREATE INDEX IF NOT EXISTS readings_user_date ON readings (user_id, invoice_date);
CREATE INDEX IF NOT EXISTS readings_user_read_at ON readings (user_id, read_at);

-- The same invoice read twice (the same photo again, or another photo of it) is one
-- invoice: lists, totals and exports only take the ids in unique_ids (the one
-- corrected by hand, else the first read). The others stay, so a link to one
-- still opens and "apagar repetidas" can remove them. See src/server/store.ts.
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
CREATE OR REPLACE VIEW unique_photos AS SELECT user_id, id, read_at, edited, doc_key FROM (
    SELECT user_id, id, read_at, edited, doc_key,
           ROW_NUMBER() OVER (PARTITION BY user_id, COALESCE(photo_key, id) ORDER BY edited DESC, read_at, id) AS rn
    FROM readings) a WHERE rn = 1;
CREATE OR REPLACE VIEW unique_ids AS SELECT user_id, id FROM (
    SELECT user_id, id,
           ROW_NUMBER() OVER (PARTITION BY user_id, COALESCE(doc_key, id) ORDER BY edited DESC, read_at, id) AS rn
    FROM unique_photos) b WHERE rn = 1;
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
try {
  const { toBeCreated, toBeAdded, runMigrations } = await getMigrations(authOptions(pool));
  await runMigrations();
  console.log(`accounts: ${toBeCreated.length} tables created, ${toBeAdded.length} updated`);
  await pool.query(SCHEMA);
  console.log("readings: ready");
} finally {
  await pool.end();
}
