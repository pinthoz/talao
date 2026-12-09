// Read an invoice: the photo goes to the computer that runs the model, through
// its tunnel. The page shrinks large photos first (Vercel takes up to 4.5 MB).
import { body, handle, HttpError, json, refuseFormBody, requireUser, sameOrigin } from "@/server/http";
import { extract } from "@/server/model";

// Seconds this function may run (the most Vercel's Hobby plan allows without fluid
// compute). Readings take 5–25 s; the wait for the model stops about 2 s before
// this runs out (at most 55 s) and answers 504 "O modelo demorou demasiado a responder."
export const maxDuration = 60;

export const POST = handle(async (request) => {
  const deadline = Date.now() + maxDuration * 1000;
  sameOrigin(request);
  refuseFormBody(request);
  await requireUser(request);
  const image = await body(request, 4_400_000, "A imagem é demasiado grande (máximo 4 MB depois de reduzida).");
  if (!image.byteLength) throw new HttpError(400, "Não recebi nenhuma imagem.");
  const items = new URL(request.url).searchParams.get("items") !== "0";
  return json(await extract(image, request.headers.get("content-type") ?? "", items, deadline));
});
