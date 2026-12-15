// The app's frame: the header on every view, then the view for the URL.
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { DropAnywhere } from "./components/DropAnywhere";
import { Footer } from "./components/Footer";
import { Header } from "./components/Header";
import { ReadPage } from "./components/read/ReadPage";
import { BatchPage } from "./components/views/BatchPage";
import { HistoryPage } from "./components/views/HistoryPage";
import { ReadingPage } from "./components/views/ReadingPage";
import { SettingsPage } from "./components/views/SettingsPage";
import { SpendingPage } from "./components/views/SpendingPage";
import { useRouteFocus } from "./components/views/usePageState";
import { ArchiveProvider } from "./context/Archive";
import { BatchProvider } from "./context/Batch";
import { ServerProvider, useServer } from "./context/Server";
import { SettingsProvider } from "./context/Settings";
import { ToastProvider } from "./context/Toasts";
import { LanguageProvider, useT } from "./lib/i18n";

/** When the app (FastAPI) does not answer, say so and how to start it. */
function AppDownNotice() {
  const { appDown } = useServer();
  const t = useT();
  if (!appDown) return null;
  return (
    <div className="app-down" role="alert">
      <b>{t("A app não está a responder.")}</b> {t("Arranca-a noutra janela com")} <code>.\scripts\start.ps1</code>
      {" "}{t("ou com")} <code>.\scripts\dev.ps1</code>{t(", que arranca também esta página. A página volta sozinha.")}
    </div>
  );
}

/** Focus follows a move to another view (components/views/usePageState.ts). */
function RouteFocus() {
  useRouteFocus(useLocation().pathname);
  return null;
}

export function App() {
  return (
    <LanguageProvider>
    <ToastProvider>
      <SettingsProvider>
        <ServerProvider>
          <ArchiveProvider>
          <BatchProvider>
            <Header />
            <AppDownNotice />
            <DropAnywhere />
            <RouteFocus />
            <Routes>
              <Route path="/" element={<ReadPage />} />
              <Route path="/historico" element={<HistoryPage />} />
              <Route path="/historico/:id" element={<ReadingPage />} />
              <Route path="/despesas" element={<SpendingPage />} />
              <Route path="/lote" element={<BatchPage />} />
              <Route path="/definicoes" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
            <Footer />
          </BatchProvider>
          </ArchiveProvider>
        </ServerProvider>
      </SettingsProvider>
    </ToastProvider>
    </LanguageProvider>
  );
}
