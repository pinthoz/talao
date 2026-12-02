"use client";
// Sign in, or create an account (only emails the site allows; see TALAO_ALLOWED_EMAILS).
import { useState, type FormEvent } from "react";
import { authClient } from "@/lib/auth-client";

type Mode = "entrar" | "criar";

function message(error: { status?: number; message?: string } | null, mode: Mode): string {
  if (!error) return "";
  if (mode === "entrar" && (error.status === 401 || error.status === 400)) return "Email ou palavra-passe errados.";
  if (error.status === 403) return error.message || "Este email não tem acesso.";
  if (error.status === 422 || /exist/i.test(error.message ?? "")) return "Já existe uma conta com este email. Entra com ela.";
  if (/password/i.test(error.message ?? "")) return "A palavra-passe precisa de pelo menos 10 caracteres.";
  return error.message || "Não deu. Tenta outra vez.";
}

export function SignIn() {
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
        <div className="auth-mark">
          <img src="/logo.png" alt="" width={44} height={44} />
          <span className="mark-word">talão<span className="mark-dot">.</span></span>
        </div>
        <p className="auth-lead">{mode === "entrar" ? "Entra para ler faturas e ver as tuas despesas." : "Cria a tua conta. Só emails autorizados."}</p>
        <form onSubmit={submit} className="auth-form">
          {mode === "criar" && (
            <label>nome<input name="name" className="field" autoComplete="name" /></label>
          )}
          <label>email<input name="email" type="email" className="field" required autoComplete="email" /></label>
          <label>palavra-passe
            <input name="password" type="password" className="field" required minLength={mode === "criar" ? 10 : undefined}
              autoComplete={mode === "entrar" ? "current-password" : "new-password"} />
          </label>
          {error && <p className="err" role="alert">{error}</p>}
          <button type="submit" className="auth-submit" disabled={busy}>{busy ? "…" : mode === "entrar" ? "entrar" : "criar conta"}</button>
        </form>
        <button type="button" className="link-button" onClick={() => { setMode(mode === "entrar" ? "criar" : "entrar"); setError(""); }}>
          {mode === "entrar" ? "ainda não tens conta? criar" : "já tens conta? entrar"}
        </button>
      </div>
    </main>
  );
}
