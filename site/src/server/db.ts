// One Postgres pool per server instance (Neon's pooled connection string).
import { Pool } from "pg";

const globalPool = globalThis as unknown as { talaoPool?: Pool };

export function pool(): Pool {
  if (!globalPool.talaoPool) {
    const connectionString = process.env.DATABASE_URL;
    if (!connectionString) throw new Error("DATABASE_URL is not set (see .env.example).");
    globalPool.talaoPool = new Pool({ connectionString, max: 5, idleTimeoutMillis: 10_000 });
  }
  return globalPool.talaoPool;
}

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
    const result = await work(run);
    await client.query("COMMIT");
    return result;
  } catch (error) {
    await client.query("ROLLBACK").catch(() => { broken = true; });
    throw error;
  } finally {
    client.release(broken); // a connection that could not roll back is closed, not reused
  }
}
