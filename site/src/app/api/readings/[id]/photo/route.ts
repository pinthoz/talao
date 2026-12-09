import { handle, HttpError, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle<{ params: Promise<{ id: string }> }>(async (request, { params }) => {
  const user = await requireUser(request);
  const photo = await store.photo(user.id, (await params).id);
  if (!photo) throw new HttpError(404, "Essa fatura não tem foto guardada.");
  return new Response(new Uint8Array(photo), { headers: {
    "Content-Type": "image/jpeg", "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
  } });
});
