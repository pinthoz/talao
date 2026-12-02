// Every view needs an account; the views themselves run in the browser (Shell).
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Shell } from "@/components/Shell";
import { sessionFrom } from "@/server/auth";

export default async function AppLayout({ children }: { children: ReactNode }) {
  const session = await sessionFrom(await headers());
  if (!session) redirect("/entrar");
  return <Shell account={{ email: session.user.email, name: session.user.name }}>{children}</Shell>;
}
