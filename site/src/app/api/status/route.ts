// The model on the computer: is it reachable, and which model does it serve?
import { handle, json, requireUser } from "@/server/http";
import { status } from "@/server/model";

export const GET = handle(async (request) => {
  await requireUser(request);
  return json(await status());
});
