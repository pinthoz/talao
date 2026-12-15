// Accounts: email and password (better-auth), kept in the same Postgres as the
// readings. Only the emails in TALAO_ALLOWED_EMAILS can create an account, so
// strangers cannot use the computer that runs the model.
//
// No path aliases here: scripts/migrate.mts imports this file directly with Node.
import { APIError } from "better-auth/api";
import type { BetterAuthOptions } from "better-auth";
import type { Pool } from "pg";

export function allowedEmails(): string[] {
  return (process.env.TALAO_ALLOWED_EMAILS ?? "").split(",").map((email) => email.trim().toLowerCase()).filter(Boolean);
}

export function authOptions(database: Pool): BetterAuthOptions {
  return {
    appName: "talão",
    database,
    emailAndPassword: { enabled: true, minPasswordLength: 10, autoSignIn: true },
    session: {
      expiresIn: 60 * 60 * 24 * 30,
      updateAge: 60 * 60 * 24,
      // A signed copy of the session in a cookie, trusted for 5 minutes: most
      // requests skip the session lookup in Postgres. Signing out ends it at once
      // on this browser; a session removed elsewhere lasts at most those 5 minutes.
      cookieCache: { enabled: true, maxAge: 5 * 60 },
    },
    // Counted in Postgres (the "rateLimit" table, made by scripts/migrate.mts), not
    // in each serverless instance's memory, so the limits hold across instances.
    // 100 requests a minute per address and path (better-auth's default); signing in
    // with a password at most 10 times in 15 minutes, and creating an account at
    // most 5 times an hour, per address (these replace better-auth's 3 per 10 s for
    // those two paths). Reading the session is not counted (the pages ask for it
    // often, and it would be one database write each time).
    rateLimit: {
      storage: "database",
      window: 60,
      max: 100,
      customRules: {
        "/get-session": false,
        "/sign-in/email": { window: 15 * 60, max: 10 },
        "/sign-up/email": { window: 60 * 60, max: 5 },
      },
    },
    databaseHooks: {
      user: {
        create: {
          before: async (user) => {
            if (!allowedEmails().includes(String(user.email).toLowerCase())) {
              throw new APIError("FORBIDDEN", { message: "Este email não tem acesso. Pede a quem gere a talão para o autorizar." });
            }
            return { data: user };
          },
        },
      },
    },
  };
}
