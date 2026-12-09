// Read an invoice: the photo goes to the computer that runs the model, through
// its tunnel. The page shrinks large photos first (Vercel takes up to 4.5 MB).
import { body, handle, HttpError, json, refuseFormBody, requireUser, sameOrigin } from "@/server/http";
import { extract } from "@/server/model";

export const maxDuration = 60;

export const POST = handle(async (request) => {
  sameOrigin(request);
  refuseFormBody(request);
  await requireUser(request);
  const image = await body(request, 4_400_000, "A imagem é demasiado grande (máximo 4 MB depois de reduzida).");
  if (!image.byteLength) throw new HttpError(400, "Não recebi nenhuma imagem.");
  const items = new URL(request.url).searchParams.get("items") !== "0";
  return json(await extract(image, request.headers.get("content-type") ?? "", items));
});
