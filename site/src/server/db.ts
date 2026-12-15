// One Postgres pool per server instance (Neon's pooled connection string).
//
// Timeouts: Neon's pooler (PgBouncer, transaction mode) refuses startup parameters
// such as `options=-c statement_timeout=…` or pg's own `statement_timeout`, and a
// session SET would leak to other clients. So a transaction sets its own with SET
// LOCAL (STATEMENT_TIMEOUT_MS), and every query also has a client-side limit a
// little longer (query_timeout): past it the call fails and its connection is
// closed instead of reused.
import { attachDatabasePool } from "@vercel/functions";
import { Pool } from "pg";

const STATEMENT_TIMEOUT_MS = 15_000;
const QUERY_TIMEOUT_MS = 20_000;

const globalPool = globalThis as unknown as { talaoPool?: Pool };

export function pool(): Pool {
  if (!globalPool.talaoPool) {
    const connectionString = process.env.DATABASE_URL;
    if (!connectionString) throw new Error("DATABASE_URL is not set (see .env.example).");
    const created = new Pool({
      connectionString, max: 5, idleTimeoutMillis: 10_000,
      // A Neon compute waking up takes a few hundred ms; 8 s means it is not coming.
      connectionTimeoutMillis: 8_000,
      query_timeout: QUERY_TIMEOUT_MS,
    });
    // An idle connection that breaks (Neon suspending the compute, a network blip)
    // is an 'error' event on the pool: without a listener it would end the process.
    created.on("error", (error) => console.error("Postgres pool: idle connection failed", error));
    // On Vercel (Fluid compute), closes idle connections before the instance is
    // suspended, so they are not left open on Neon's side.
    attachDatabasePool(created);
    globalPool.talaoPool = created;
  }
  return globalPool.talaoPool;
}

/** pg's error when query_timeout ran out: the query may still be running on the server. */
const clientTimedOut = (error: unknown) => error instanceof Error && error.message === "Query read timeout";

export type Query = <T extends Record<string, unknown> = Record<string, unknown>>(text: string, values?: unknown[]) => Promise<T[]>;

export const query: Query = async <T extends Record<string, unknown> = Record<string, unknown>>(
  text: string, values: unknown[] = [],
): Promise<T[]> => {
  const result = await pool().query(text, values);
  return result.rows as T[];
};

/** Runs `work` in one transaction on one connection: all of it is kept, or none. */
export async function transaction<T>(work: (query: Query) => Promise<T>): Promise<T> {
  const client = await pool().connect();
  const run: Query = async <R extends Record<string, unknown> = Record<string, unknown>>(text: string, values: unknown[] = []) =>
    (await client.query(text, values)).rows as R[];
  let broken = false;
  try {
    await client.query("BEGIN");
    // Ends with the transaction, so it never reaches another client of the pooler.
    await client.query(`SET LOCAL statement_timeout = ${STATEMENT_TIMEOUT_MS}`);
    const result = await work(run);
    await client.query("COMMIT");
    return result;
  } catch (error) {
    // After a client-side timeout the connection is still busy: close it, do not wait.
    if (clientTimedOut(error)) broken = true;
    else await client.query("ROLLBACK").catch(() => { broken = true; });
    throw error;
  } finally {
    client.release(broken); // a connection that could not roll back is closed, not reused
  }
}
