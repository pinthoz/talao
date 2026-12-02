import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { SignIn } from "@/components/SignIn";
import { sessionFrom } from "@/server/auth";

export const metadata = { title: "entrar · talão" };

export default async function SignInPage() {
  if (await sessionFrom(await headers())) redirect("/");
  return <SignIn />;
}
