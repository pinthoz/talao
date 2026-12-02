import { handle, json, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle(async (request) => {
  const user = await requireUser(request);
  return json(await store.storage(user.id));
});
