"use client";
// Sign in, or create an account (only emails the site allows; see TALAO_ALLOWED_EMAILS).
import { useEffect, useState, type FormEvent } from "react";
import { TicketIcon } from "@/components/icons";
import { authClient } from "@/lib/auth-client";
import { LangSwitch, LanguageProvider, t, useT } from "@/lib/i18n";

type Mode = "entrar" | "criar";

function message(error: { status?: number; message?: string } | null, mode: Mode): string {
  if (!error) return "";
  if (mode === "entrar" && (error.status === 401 || error.status === 400)) return t("Email ou palavra-passe errados.");
  if (error.status === 403) return error.message ? t(error.message) : t("Este email não tem acesso.");
  if (error.status === 422 || /exist/i.test(error.message ?? "")) return t("Já existe uma conta com este email. Entra com ela.");
  if (/password/i.test(error.message ?? "")) return t("A palavra-passe precisa de pelo menos 10 caracteres.");
  return error.message || t("Não deu. Tenta outra vez.");
}

/** The language comes from this browser, so the form renders after it opens. */
export function SignIn() {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  return ready ? <LanguageProvider><SignInForm /></LanguageProvider> : null;
}

function SignInForm() {
  const t = useT();
  const [mode, setMode] = useState<Mode>("entrar");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setBusy(true);
    setError("");
    const result = mode === "entrar"
      ? await authClient.signIn.email({ email, password })
      : await authClient.signUp.email({ email, password, name: String(form.get("name") ?? "").trim() || email.split("@")[0] });
    setBusy(false);
    if (result.error) { setError(message(result.error, mode)); return; }
    window.location.assign("/");
  }

  return (
    <main className="auth">
      <div className="auth-card">
        <div className="auth-top">
          <div className="auth-mark">
            <img src="/logo.png" alt="" width={44} height={44} />
            <span className="mark-word">talão<span className="mark-dot">.</span></span>
          </div>
          <LangSwitch />
        </div>
        <p className="auth-lead">{mode === "entrar" ? t("Entra para ler faturas e ver as tuas despesas.") : t("Cria a tua conta. Só emails autorizados.")}</p>
        <form onSubmit={submit} className="auth-form">
          {mode === "criar" && (
            <label>{t("nome")}<input name="name" className="field" autoComplete="name" /></label>
          )}
          <label>{t("email")}<input name="email" type="email" className="field" required autoComplete="email" /></label>
          <label>{t("palavra-passe")}
            <input name="password" type="password" className="field" required minLength={mode === "criar" ? 10 : undefined}
              autoComplete={mode === "entrar" ? "current-password" : "new-password"} />
          </label>
          {error && <p className="err" role="alert">{error}</p>}
          <button type="submit" className="auth-submit" disabled={busy}>{busy ? "…" : mode === "entrar" ? t("entrar") : t("criar conta")}</button>
        </form>
        <span className="ticket-row inline">
          <button type="button" className="ticket quiet" onClick={() => { setMode(mode === "entrar" ? "criar" : "entrar"); setError(""); }}>
            <TicketIcon name="user" />{mode === "entrar" ? t("ainda não tens conta? criar") : t("já tens conta? entrar")}
          </button>
        </span>
      </div>
    </main>
  );
}
