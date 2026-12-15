"use client";
// The views' frame in the browser: settings, the model on the computer, the
// history, the header. The views read localStorage and window, so they only
// render in the browser (the server sends the empty frame).
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState, type ReactNode } from "react";
import { AccountContext, type Account } from "../context/Account";
import { ArchiveProvider } from "../context/Archive";
import { BatchProvider } from "../context/Batch";
import { ServerProvider, useServer } from "../context/Server";
import { SettingsProvider } from "../context/Settings";
import { ToastProvider } from "../context/Toasts";
import { LanguageProvider, useT } from "../lib/i18n";
import { DropAnywhere } from "./DropAnywhere";
import { Footer } from "./Footer";
import { Header } from "./Header";
import { useRouteFocus } from "./views/usePageState";

function Notices() {
  const { appDown, status } = useServer();
  const t = useT();
  if (appDown) {
    return <div className="app-down" role="alert"><b>{t("Sem ligação ao site.")}</b> {t("Verifica a internet; a página volta sozinha.")}</div>;
  }
  if (status && status.reachable === false) {
    return (
      <div className="app-down" role="status">
        <b>{t("O computador com o modelo está desligado.")}</b> {t("O histórico e as despesas funcionam; para ler faturas, liga-o e corre")}{" "}
        <code>.\scripts\tunnel.ps1</code>.
      </div>
    );
  }
  return null;
}

/** Focus follows a move to another view (views/usePageState.ts). */
function RouteFocus() {
  useRouteFocus(usePathname() ?? "/");
  return null;
}

export function Shell({ account, children }: { account: Account; children: ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  if (!ready) return null;
  return (
    <LanguageProvider>
    <AccountContext.Provider value={account}>
      <ToastProvider>
        <SettingsProvider>
          <ServerProvider>
            <ArchiveProvider>
            <BatchProvider>
              <Header />
              <Notices />
              <DropAnywhere />
              <RouteFocus />
              <Suspense fallback={null}>{children}</Suspense>
              <Footer />
            </BatchProvider>
            </ArchiveProvider>
          </ServerProvider>
        </SettingsProvider>
      </ToastProvider>
    </AccountContext.Provider>
    </LanguageProvider>
  );
}
