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
    session: { expiresIn: 60 * 60 * 24 * 30, updateAge: 60 * 60 * 24 },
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
