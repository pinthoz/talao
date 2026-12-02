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
