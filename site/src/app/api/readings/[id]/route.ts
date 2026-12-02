import { handle, HttpError, json, requireUser, sameOrigin } from "@/server/http";
import * as store from "@/server/store";

type Context = { params: Promise<{ id: string }> };

export const GET = handle<Context>(async (request, { params }) => {
  const user = await requireUser(request);
  const reading = await store.get(user.id, (await params).id);
  if (!reading) throw new HttpError(404, "Essa fatura não está no histórico.");
  return json(reading);
});

export const DELETE = handle<Context>(async (request, { params }) => {
  sameOrigin(request);
  const user = await requireUser(request);
  if (!(await store.remove(user.id, (await params).id))) throw new HttpError(404, "Essa fatura não está no histórico.");
  return json({ deleted: 1 });
});
