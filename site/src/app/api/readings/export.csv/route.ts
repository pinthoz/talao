// The history as CSV, streamed (it can be larger than Vercel's 4.5 MB answer limit).
import { handle, requireUser, streamed } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  const p = new URL(request.url).searchParams;
  const withItems = p.get("items") === "1";
  const filters = { q: p.get("q") ?? "", category: p.get("category") ?? "",
    date_from: p.get("date_from") ?? "", date_to: p.get("date_to") ?? "" };
  return streamed(store.csvExport(user.id, filters, withItems), {
    "Content-Type": "text/csv; charset=utf-8",
    "Content-Disposition": `attachment; filename="${withItems ? "talao-artigos.csv" : "talao-faturas.csv"}"`,
  });
});
