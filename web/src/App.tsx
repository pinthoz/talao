// The app's frame: the header on every view, then the view for the URL.
import { Navigate, Route, Routes } from "react-router-dom";
import { Header } from "./components/Header";
import { ReadPage } from "./components/read/ReadPage";
import { BatchPage } from "./components/views/BatchPage";
import { HistoryPage } from "./components/views/HistoryPage";
import { ReadingPage } from "./components/views/ReadingPage";
import { SettingsPage } from "./components/views/SettingsPage";
import { SpendingPage } from "./components/views/SpendingPage";
import { ArchiveProvider } from "./context/Archive";
import { ServerProvider, useServer } from "./context/Server";
import { SettingsProvider } from "./context/Settings";
import { ToastProvider } from "./context/Toasts";

/** When the app (FastAPI) does not answer, say so and how to start it. */
function AppDownNotice() {
  const { appDown } = useServer();
  if (!appDown) return null;
  return (
    <div className="app-down" role="alert">
      <b>A app não está a responder.</b> Arranca-a noutra janela com <code>.\scripts\start.ps1</code>
      {" "}(ou usa <code>.\scripts\dev.ps1</code>, que arranca a app e esta página de uma vez). A página volta sozinha.
    </div>
  );
}

export function App() {
  return (
    <ToastProvider>
      <SettingsProvider>
        <ServerProvider>
          <ArchiveProvider>
            <Header />
            <AppDownNotice />
            <Routes>
              <Route path="/" element={<ReadPage />} />
              <Route path="/historico" element={<HistoryPage />} />
              <Route path="/historico/:id" element={<ReadingPage />} />
              <Route path="/despesas" element={<SpendingPage />} />
              <Route path="/lote" element={<BatchPage />} />
              <Route path="/definicoes" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </ArchiveProvider>
        </ServerProvider>
      </SettingsProvider>
    </ToastProvider>
  );
}
