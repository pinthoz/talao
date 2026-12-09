// A reading's thumbnail (the lists carry only has_thumb, not the image).
import { handle, HttpError, requireUser } from "@/server/http";
import * as store from "@/server/store";

export const GET = handle<{ params: Promise<{ id: string }> }>(async (request, { params }) => {
  const user = await requireUser(request);
  const thumb = await store.thumbImage(user.id, (await params).id);
  if (!thumb) throw new HttpError(404, "Essa fatura não tem miniatura guardada.");
  return new Response(new Uint8Array(thumb.data), { headers: {
    "Content-Type": thumb.type, "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
  } });
});
