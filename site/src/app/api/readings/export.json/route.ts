import { handle, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  const readings = await store.all(user.id, {}, "read_at", "asc");
  const body = JSON.stringify({ exported_at: new Date().toISOString(), readings }, null, 2);
  return new Response(body, { headers: {
    "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store",
    "Content-Disposition": 'attachment; filename="talao-historico.json"',
  } });
});
