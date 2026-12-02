import { handle, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  const p = new URL(request.url).searchParams;
  const withItems = p.get("items") === "1";
  const readings = await store.all(user.id, { q: p.get("q") ?? "", category: p.get("category") ?? "",
    date_from: p.get("date_from") ?? "", date_to: p.get("date_to") ?? "" });
  return new Response(store.toCsv(readings, withItems), { headers: {
    "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "no-store",
    "Content-Disposition": `attachment; filename="${withItems ? "talao-artigos.csv" : "talao-faturas.csv"}"`,
  } });
});
