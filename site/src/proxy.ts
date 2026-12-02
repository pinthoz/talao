// Pages need an account: without a session cookie, go to /entrar. This is only a
// quick check; the pages' layout and every /api route check the session itself.
import { getSessionCookie } from "better-auth/cookies";
import { NextResponse, type NextRequest } from "next/server";

export function proxy(request: NextRequest) {
  if (!getSessionCookie(request)) return NextResponse.redirect(new URL("/entrar", request.url));
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api/|entrar|_next/|favicon.png|logo.png|apple-touch-icon.png).*)"],
};
