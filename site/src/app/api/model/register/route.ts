// The computer that runs the model tells the site where its tunnel is
// (scripts/tunnel.ps1), with the shared key: Authorization: Bearer <TALAO_API_KEY>.
import { timingSafeEqual } from "node:crypto";
import { handle, HttpError, json } from "@/server/http";
import { apiKey, registerModelUrl } from "@/server/model";

function authorized(request: Request): boolean {
  const key = apiKey();
  const given = (request.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "");
  if (!key || !given || given.length !== key.length) return false;
  return timingSafeEqual(Buffer.from(given), Buffer.from(key));
}

export const POST = handle(async (request) => {
  if (!authorized(request)) throw new HttpError(401, "Chave inválida.");
  const payload = await request.json().catch(() => null) as { url?: unknown } | null;
  let url: URL;
  try { url = new URL(String(payload?.url ?? "")); } catch { throw new HttpError(400, "Endereço inválido."); }
  if (url.protocol !== "https:") throw new HttpError(400, "O endereço tem de ser https.");
  await registerModelUrl(url.origin);
  return json({ url: url.origin });
});
