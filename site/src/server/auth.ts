import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { authOptions } from "./auth-options";
import { pool } from "./db";

const globalAuth = globalThis as unknown as { talaoAuth?: ReturnType<typeof create> };

function create() {
  const options = authOptions(pool());
  return betterAuth({ ...options, plugins: [nextCookies()] });
}

/** Built on first use, so `next build` does not need the database. */
export function auth() {
  globalAuth.talaoAuth ??= create();
  return globalAuth.talaoAuth;
}

export async function sessionFrom(headers: Headers) {
  return auth().api.getSession({ headers });
}
