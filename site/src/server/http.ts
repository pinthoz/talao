// Route handler plumbing: errors as {"error": "<Portuguese text>"} (what the
// page's lib/api.ts expects), the signed-in user, and same-origin writes.
import { sessionFrom } from "./auth";

export class HttpError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store", ...headers } });
}

export interface User { id: string; email: string; name: string }

export async function requireUser(request: Request): Promise<User> {
  const session = await sessionFrom(request.headers);
  if (!session) throw new HttpError(401, "Tens de entrar na tua conta.");
  return { id: session.user.id, email: session.user.email, name: session.user.name };
}

/** Writes come from the site's own pages, never from another site's. */
export function sameOrigin(request: Request): void {
  const origin = request.headers.get("origin");
  if (!origin) return;
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host") ?? "";
  let originHost = "";
  try { originHost = new URL(origin).host; } catch { /* not a URL */ }
  if (originHost !== host) throw new HttpError(403, "Pedido de outro site recusado.");
}

type Handler<C> = (request: Request, context: C) => Promise<Response>;

export function handle<C>(handler: Handler<C>): Handler<C> {
  return async (request, context) => {
    try {
      return await handler(request, context);
    } catch (error) {
      if (error instanceof HttpError) return json({ error: error.message }, error.status);
      console.error(error);
      return json({ error: "Erro no servidor. Tenta outra vez." }, 500);
    }
  };
}

/** The request body, refused when it is larger than `limit` bytes. */
export async function body(request: Request, limit: number, message: string): Promise<ArrayBuffer> {
  const declared = Number(request.headers.get("content-length") ?? 0);
  if (declared > limit) throw new HttpError(413, message);
  const data = await request.arrayBuffer();
  if (data.byteLength > limit) throw new HttpError(413, message);
  return data;
}
