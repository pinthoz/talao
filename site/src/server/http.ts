// Route handler plumbing: errors as {"error": "<Portuguese text>"} (what the
// page's lib/api.ts expects), the signed-in user, and same-origin writes.
import { sessionFrom } from "./auth";

export class HttpError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

/** Same as Response.json (which not every TS lib declares): JSON body, application/json. */
export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
  });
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

/**
 * A JSON write must say so. Another site's form can only send form or text bodies
 * without the browser asking first, so this also covers requests without Origin.
 */
export function requireJson(request: Request): void {
  const type = (request.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (type !== "application/json") throw new HttpError(415, "O pedido tem de ser JSON (Content-Type: application/json).");
}

/** Bodies a cross-site form can send without a preflight: never what the pages send. */
export function refuseFormBody(request: Request): void {
  const type = (request.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (type === "application/x-www-form-urlencoded" || type === "multipart/form-data" || type === "text/plain") {
    throw new HttpError(415, "Tipo de pedido recusado.");
  }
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

/**
 * An answer sent part by part (exports of any size: Vercel caps a buffered answer
 * at 4.5 MB). The first part is awaited before answering, so a failure there is
 * still an ordinary error; a later one ends the download early.
 */
export async function streamed(parts: AsyncGenerator<string>, headers: Record<string, string>): Promise<Response> {
  const encoder = new TextEncoder();
  let next = await parts.next();
  const stream = new ReadableStream<Uint8Array>({
    async pull(controller) {
      if (next.done) { controller.close(); return; }
      controller.enqueue(encoder.encode(next.value));
      try {
        next = await parts.next();
      } catch (error) {
        console.error(error);
        controller.error(error);
      }
    },
    async cancel() { await parts.return(undefined); },
  });
  return new Response(stream, { headers: { "Cache-Control": "no-store", ...headers } });
}

/** The request body, refused when it is larger than `limit` bytes. */
export async function body(request: Request, limit: number, message: string): Promise<ArrayBuffer> {
  const declared = Number(request.headers.get("content-length") ?? 0);
  if (declared > limit) throw new HttpError(413, message);
  const data = await request.arrayBuffer();
  if (data.byteLength > limit) throw new HttpError(413, message);
  return data;
}
