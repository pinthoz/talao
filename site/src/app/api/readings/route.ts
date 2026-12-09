// The history of the signed-in account: list (with filters), save, delete all.
import { body, handle, HttpError, json, requireJson, requireUser, sameOrigin } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  const p = new URL(request.url).searchParams;
  const filters = { q: p.get("q") ?? "", category: p.get("category") ?? "", date_from: p.get("date_from") ?? "", date_to: p.get("date_to") ?? "" };
  return json(await store.search(user.id, filters, p.get("sort") ?? "date", p.get("order") ?? "desc",
    Number(p.get("limit") ?? 50), Number(p.get("offset") ?? 0)));
});

export const POST = handle(async (request) => {
  sameOrigin(request);
  requireJson(request);
  const user = await requireUser(request);
  const data = await body(request, 4_400_000, "A fatura é demasiado grande para guardar.");
  let reading: unknown;
  try { reading = JSON.parse(new TextDecoder().decode(data)); } catch { throw new HttpError(400, "Pedido inválido."); }
  return json(await store.save(user.id, reading));
});

export const DELETE = handle(async (request) => {
  sameOrigin(request);
  const user = await requireUser(request);
  if (new URL(request.url).searchParams.get("confirm") !== "1") throw new HttpError(400, "Para apagar tudo, confirma (confirm=1).");
  return json({ deleted: await store.removeAll(user.id) });
});
