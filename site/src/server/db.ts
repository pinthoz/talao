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

export async function query<T extends Record<string, unknown> = Record<string, unknown>>(
  text: string, values: unknown[] = [],
): Promise<T[]> {
  const result = await pool().query(text, values);
  return result.rows as T[];
}
