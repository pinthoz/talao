import { handle, json, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  const p = new URL(request.url).searchParams;
  return json(await store.stats(user.id, p.get("date_from") ?? "", p.get("date_to") ?? ""));
});
