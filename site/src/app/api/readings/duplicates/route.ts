// Readings left out of the lists because that invoice is already in the history:
// how many, and removing them.
import { handle, HttpError, json, requireUser, sameOrigin } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  return json({ count: await store.duplicates(user.id) });
});

export const DELETE = handle(async (request) => {
  sameOrigin(request);
  const user = await requireUser(request);
  if (new URL(request.url).searchParams.get("confirm") !== "1") throw new HttpError(400, "Para apagar as repetidas, confirma (confirm=1).");
  return json({ deleted: await store.removeDuplicates(user.id) });
});
