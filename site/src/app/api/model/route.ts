// Switching models happens on the computer that runs them, not from the site.
import { handle, HttpError } from "@/server/http";

export const POST = handle(async () => {
  throw new HttpError(403, "O modelo troca-se no computador que o corre (na app local, porta 8790).");
});
