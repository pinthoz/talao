// The model runs on a computer (the talão app, `scripts/tunnel.ps1`), reached
// through a tunnel. That computer registers its current address here, with
// TALAO_REGISTER_KEY (or TALAO_API_KEY when that is not set); the site then calls
// it with TALAO_API_KEY. Neither key reaches the browser.
import { isIP } from "node:net";
import type { ModelInfo, ReadResult, ServerStatus } from "@/lib/types";
import { query } from "./db";
import { HttpError } from "./http";

const PC_OFF = "O computador com o modelo não está ligado. Liga-o e corre .\\scripts\\tunnel.ps1.";

/** The key the site sends to the model's computer. */
export function apiKey(): string {
  return process.env.TALAO_API_KEY ?? "";
}

/** The key that may register the tunnel's address: TALAO_REGISTER_KEY, else TALAO_API_KEY. */
export function registerKey(): string {
  return process.env.TALAO_REGISTER_KEY || apiKey();
}

/** Hosts a registered address may have (TALAO_MODEL_HOSTS, comma-separated; "*.x" is any name under x). */
function allowedHosts(): string[] {
  return (process.env.TALAO_MODEL_HOSTS || "*.trycloudflare.com")
    .split(",").map((host) => host.trim().toLowerCase().replace(/\.$/, "")).filter(Boolean);
}

/**
 * The origin of a tunnel address the site may send photos (and TALAO_API_KEY) to,
 * or null: https on the default port, a DNS name (no IP address, localhost or
 * local network name) that TALAO_MODEL_HOSTS allows.
 */
export function tunnelOrigin(text: string): string | null {
  let url: URL;
  try { url = new URL(text); } catch { return null; }
  // Refuses addresses with credentials or a port; no secret here. ggignore
  if (url.protocol !== "https:" || url.username || url.password || url.port) return null; // ggignore
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  if (!host || host.startsWith("[") || isIP(host) || !host.includes(".")) return null;
  if (host === "localhost" || /\.(localhost|local|localdomain|internal|intranet|lan|home|corp|home\.arpa)$/.test(host)) return null;
  const allowed = allowedHosts().some((pattern) =>
    pattern.startsWith("*.") ? host.endsWith(pattern.slice(1)) : host === pattern);
  return allowed ? `https://${host}` : null;
}

// The address, kept for 30 s per server instance: /api/status is polled.
const URL_TTL_MS = 30_000;
let cachedUrl: { url: string; at: number } | null = null;

export async function modelUrl(): Promise<string> {
  if (cachedUrl && Date.now() - cachedUrl.at < URL_TTL_MS) return cachedUrl.url;
  const rows = await query<{ url: string }>("SELECT url FROM model_endpoint WHERE id = 1");
  // A registered address is checked again here: one saved before these checks
  // existed, or under other TALAO_MODEL_HOSTS, is not used.
  const registered = rows[0]?.url ? tunnelOrigin(rows[0].url) : null;
  const url = (registered || process.env.TALAO_MODEL_URL || "").replace(/\/+$/, "");
  cachedUrl = { url, at: Date.now() };
  return url;
}

/** `origin` must come from tunnelOrigin. */
export async function registerModelUrl(origin: string): Promise<void> {
  await query(
    `INSERT INTO model_endpoint (id, url, updated_at) VALUES (1, $1, now())
     ON CONFLICT (id) DO UPDATE SET url = EXCLUDED.url, updated_at = now()`, [origin]);
  cachedUrl = { url: origin, at: Date.now() };
}

/** The page translates this text (lib/i18n); keep the two the same. */
const TOO_SLOW = "O modelo demorou demasiado a responder.";

/** AbortSignal.timeout's error: the computer answered too late, it is not off. */
const timedOut = (error: unknown) => (error as { name?: unknown } | null)?.name === "TimeoutError";

async function call(path: string, init: RequestInit = {}, timeoutMs = 5000): Promise<Response> {
  const base = await modelUrl();
  if (!base) throw new HttpError(503, PC_OFF);
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      ...init,
      headers: { ...(init.headers as Record<string, string>), Authorization: `Bearer ${apiKey()}` },
      signal: AbortSignal.timeout(timeoutMs),
      cache: "no-store",
      // Never follow a redirect: it could take the photo and TALAO_API_KEY to a
      // host that tunnelOrigin would not allow.
      redirect: "manual",
    });
  } catch (error) {
    if (timedOut(error)) throw new HttpError(504, TOO_SLOW);
    throw new HttpError(503, PC_OFF);
  }
  if (response.type === "opaqueredirect" || (response.status >= 300 && response.status < 400)) {
    await response.body?.cancel().catch(() => undefined);
    throw new HttpError(502, "O computador do modelo respondeu com um redirecionamento, que não sigo.");
  }
  return response;
}

interface Health { model_server: "up" | "down"; served_model: string | null; switching: boolean }
interface Models { served: string | null; models: ModelInfo[] }

// The models the computer offers change only when it is set up again: asked for
// at most every 10 minutes, or when it serves one that is not in the list.
const MODELS_TTL_MS = 10 * 60_000;
let cachedModels: { base: string; at: number; models: ModelInfo[] } | null = null;

async function modelList(served: string | null): Promise<ModelInfo[]> {
  const base = await modelUrl();
  const known = cachedModels?.base === base ? cachedModels : null;
  if (known && Date.now() - known.at < MODELS_TTL_MS && (!served || known.models.some((model) => model.id === served))) {
    return known.models;
  }
  try {
    const response = await call("/v1/models", {}, 2500);
    if (!response.ok) return known?.models ?? [];
    const { models } = (await response.json()) as Models;
    cachedModels = { base, at: Date.now(), models: models.map(({ id, name, note, available }) => ({ id, name, note, available })) };
    return cachedModels.models;
  } catch {
    return known?.models ?? [];
  }
}

/**
 * What the header's model button shows. `reachable` is false when the computer is
 * off. The pages ask every few seconds, so this is one short /v1/health call (the
 * address and the list of models are cached).
 */
export async function status(): Promise<ServerStatus> {
  const off: ServerStatus = { server_running: false, served: null, switching: null, busy: false, models: [], can_switch: false, reachable: false };
  try {
    const health = await call("/v1/health", {}, 2500);
    if (!health.ok) return off;
    const h = (await health.json()) as Health;
    return {
      server_running: h.model_server === "up",
      served: h.served_model,
      switching: h.switching ? "outro modelo" : null,
      busy: false,
      models: await modelList(h.served_model),
      can_switch: false,
      reachable: true,
    };
  } catch {
    return off;
  }
}

// The /v1 answer (app/api_v1.py public_result) in the page's own shape.
interface PublicInvoice {
  model: { id: string; name: string };
  fields: ReadResult["fields"];
  checks: { nif_seller_valid: boolean | null; nif_buyer_valid: boolean | null; items_sum: number | null; items_match_total: boolean | null };
  items: { description: string; quantity: string; amount: string; category: string | null; section: string | null }[] | null;
  category: string | null;
  orientation: { rotation_ccw: number; method: string };
  timings: { orientation_s: number | null; fields_s: number | null; total_s: number | null };
}

const comma = (value: number | null) => (value === null ? "" : value.toFixed(2).replace(".", ","));

function toReadResult(invoice: PublicInvoice): ReadResult {
  const items = invoice.items?.map((item) => ({
    description: item.description, quantity: item.quantity, amount: item.amount,
    category: item.category ?? "", section: item.section ?? "",
  })) ?? null;
  return {
    model: invoice.model,
    fields: invoice.fields,
    nif_valid: { nif_seller: invoice.checks.nif_seller_valid, nif_buyer: invoice.checks.nif_buyer_valid },
    items,
    items_check: items ? { items_sum: comma(invoice.checks.items_sum), total: invoice.fields.total, matches_total: invoice.checks.items_match_total } : null,
    receipt_category: invoice.category,
    rotation: invoice.orientation.rotation_ccw,
    orientation: { method: invoice.orientation.method },
    seconds: {
      orientation: invoice.timings.orientation_s ?? undefined,
      fields: invoice.timings.fields_s ?? undefined,
      total: invoice.timings.total_s ?? 0,
    },
  };
}

const MODEL_ERRORS: Record<string, [number, string]> = {
  model_server_down: [503, "O modelo não está a correr no computador. Escolhe um modelo na app local (porta 8790)."],
  switching_model: [503, "O computador está a trocar de modelo. Tenta daqui a um minuto."],
  busy: [503, "O computador do modelo está ocupado. Tenta daqui a pouco."],
  unknown_model: [503, "O computador está a servir um modelo que a talão não conhece. Escolhe um modelo na app local (porta 8790)."],
  model_start_failed: [504, "O modelo não arrancou no computador. Vê a janela do llama-server e tenta outra vez."],
  unsupported_image: [415, "Não consegui abrir esta imagem. Usa JPEG, PNG ou WebP."],
  too_large: [413, "A imagem é demasiado grande."],
  no_image: [400, "Não recebi nenhuma imagem."],
  unauthorized: [502, "O computador recusou a chave da API (TALAO_API_KEY diferente nos dois lados)."],
};

/** What Cloudflare answers, with its own HTML page, when the tunnel has no computer behind it. */
const TUNNEL_DOWN = new Set([502, 503, 504, 530]);

/**
 * Reads an invoice on the model's computer. `deadline` (ms since epoch) is when
 * the route must have answered (its maxDuration): the wait for the model ends a
 * little before it, so a slow reading is a 504 with a message, not a function
 * killed mid-request.
 */
export async function extract(image: ArrayBuffer, contentType: string, items: boolean, deadline: number): Promise<ReadResult> {
  const timeoutMs = Math.min(55_000, deadline - Date.now() - 2_000);
  if (timeoutMs < 1_000) throw new HttpError(504, TOO_SLOW);
  const response = await call(`/v1/extract?items=${items ? "true" : "false"}`, {
    method: "POST", headers: { "Content-Type": contentType || "application/octet-stream" }, body: image,
  }, timeoutMs);
  // The same timeout covers the answer's body.
  const payload = await response.json().catch((error: unknown) => {
    if (timedOut(error)) throw new HttpError(504, TOO_SLOW);
    return null;
  }) as (PublicInvoice & { error?: { code?: string } }) | null;
  if (!response.ok || !payload) {
    // No JSON and one of these: Cloudflare's own page (the computer or its tunnel
    // is off; 530 is "origin unreachable"), not an answer from the app.
    if (!payload && TUNNEL_DOWN.has(response.status)) throw new HttpError(503, PC_OFF);
    const [status, message] = MODEL_ERRORS[payload?.error?.code ?? ""] ?? [502, "O computador do modelo respondeu com um erro."];
    throw new HttpError(status, message);
  }
  return toReadResult(payload);
}
