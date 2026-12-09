// The computer that runs the model tells the site where its tunnel is
// (scripts/tunnel.ps1): Authorization: Bearer <TALAO_REGISTER_KEY, or TALAO_API_KEY
// when that is not set>, body {"url": "https://<name>.trycloudflare.com"}. Only
// addresses that TALAO_MODEL_HOSTS allows are taken (see tunnelOrigin).
import { createHash, timingSafeEqual } from "node:crypto";
import { body, handle, HttpError, json } from "@/server/http";
import { registerKey, registerModelUrl, tunnelOrigin } from "@/server/model";

/** Compared as SHA-256 digests: same length always, and no hint of the key's length. */
function sameSecret(given: string, key: string): boolean {
  const digest = (text: string) => createHash("sha256").update(text).digest();
  return timingSafeEqual(digest(given), digest(key));
}

function authorized(request: Request): boolean {
  const key = registerKey();
  const given = (request.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "");
  return Boolean(key) && Boolean(given) && sameSecret(given, key);
}

export const POST = handle(async (request) => {
  if (!authorized(request)) throw new HttpError(401, "Chave inválida.");
  const data = await body(request, 4096, "Pedido demasiado grande.");
  let payload: { url?: unknown } | null = null;
  try { payload = JSON.parse(new TextDecoder().decode(data)) as { url?: unknown } | null; } catch { /* checked below */ }
  const text = String(payload?.url ?? "");
  try { new URL(text); } catch { throw new HttpError(400, "Endereço inválido."); }
  if (!text.toLowerCase().startsWith("https:")) throw new HttpError(400, "O endereço tem de ser https.");
  const origin = tunnelOrigin(text);
  if (!origin) throw new HttpError(400, "Este endereço não é permitido (ver TALAO_MODEL_HOSTS no site).");
  await registerModelUrl(origin);
  return json({ url: origin });
});
