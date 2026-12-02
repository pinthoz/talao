"use client";
// The views' frame in the browser: settings, the model on the computer, the
// history, the header. The views read localStorage and window, so they only
// render in the browser (the server sends the empty frame).
import { Suspense, useEffect, useState, type ReactNode } from "react";
import { AccountContext, type Account } from "../context/Account";
import { ArchiveProvider } from "../context/Archive";
import { ServerProvider, useServer } from "../context/Server";
import { SettingsProvider } from "../context/Settings";
import { ToastProvider } from "../context/Toasts";
import { Header } from "./Header";

function Notices() {
  const { appDown, status } = useServer();
  if (appDown) {
    return <div className="app-down" role="alert"><b>Sem ligação ao site.</b> Verifica a internet; a página volta sozinha.</div>;
  }
  if (status && status.reachable === false) {
    return (
      <div className="app-down" role="status">
        <b>O computador com o modelo está desligado.</b> O histórico e as despesas funcionam; para ler faturas,
        liga-o e corre <code>.\scripts\tunnel.ps1</code>.
      </div>
    );
  }
  return null;
}

export function Shell({ account, children }: { account: Account; children: ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  if (!ready) return null;
  return (
    <AccountContext.Provider value={account}>
      <ToastProvider>
        <SettingsProvider>
          <ServerProvider>
            <ArchiveProvider>
              <Header />
              <Notices />
              <Suspense fallback={null}>{children}</Suspense>
            </ArchiveProvider>
          </ServerProvider>
        </SettingsProvider>
      </ToastProvider>
    </AccountContext.Provider>
  );
}
