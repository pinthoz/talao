// The whole history as JSON (no thumbnails or photos), streamed.
import { handle, requireUser, streamed } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  return streamed(store.jsonExport(user.id), {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Disposition": 'attachment; filename="talao-historico.json"',
  });
});
