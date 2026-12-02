// Settings: how readings are made, the model's computer, your data, your account.
import { useEffect, useState } from "react";
import { useAccount } from "../../context/Account";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { authClient } from "../../lib/auth-client";
import type { Storage } from "../../lib/types";
import { usePageState } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const account = useAccount();
  const { items, setItems, sound, toggleSound } = useSettings();
  const { status, served } = useServer();
  const { version, clear } = useArchive();
  const [storage, setStorage] = useState<Storage | null>(null);

  useEffect(() => { api.getStorage().then(setStorage).catch(() => setStorage(null)); }, [version]);

  const computer = !status ? "…" : status.reachable === false ? "desligado"
    : status.server_running ? `ligado, a servir ${served?.name ?? status.served ?? "um modelo"}` : "ligado, mas sem modelo a correr";

  return (
    <main className="page settings">
      <header className="page-head"><h1>Definições</h1></header>

      <section className="panel">
        <h2>leitura</h2>
        <label className="setting">
          <input type="checkbox" checked={items} onChange={(event) => setItems(event.target.checked)} />
          <span><b>ler os artigos</b><small>as linhas compradas, com categoria; mais 5 a 10 s por fatura</small></span>
        </label>
        <label className="setting">
          <input type="checkbox" checked={sound} onChange={toggleSound} />
          <span><b>som da impressora</b><small>impressão, rasgão, carimbo e o bip do leitor</small></span>
        </label>
      </section>

      <section className="panel">
        <h2>computador do modelo</h2>
        <p>{computer}</p>
        <p className="muted small">
          As faturas são lidas no computador que corre a talão, através de um túnel seguro. Para o ligar,
          corre lá <code>.\scripts\tunnel.ps1</code>. O modelo escolhe-se na app local desse computador (porta 8790).
        </p>
      </section>

      <section className="panel">
        <h2>os teus dados</h2>
        <p>{storage ? <>{storage.readings} {storage.readings === 1 ? "fatura guardada" : "faturas guardadas"} · {size(storage.bytes)}</> : "…"}</p>
        <p className="muted small">Ficam na tua conta; mais ninguém os vê. As fotos guardadas são a versão endireitada, com cerca de 1600 px.</p>
        <div className="page-tools">
          <a className="link-button" href={api.exportUrl("json")}>exportar tudo (json)</a>
          <a className="link-button" href={api.exportUrl("csv")}>faturas (csv)</a>
          <a className="link-button" href={api.exportUrl("items")}>artigos (csv)</a>
          <button type="button" className="link-button danger" disabled={!storage?.readings} onClick={async () => {
            if (!storage || !window.confirm(`Apagar as ${storage.readings} faturas do histórico, com as fotos? Não dá para desfazer.`)) return;
            await clear();
            toast("Histórico apagado");
          }}>apagar o histórico</button>
        </div>
      </section>

      <section className="panel">
        <h2>conta</h2>
        <p>{account ? <>{account.name && <>{account.name} · </>}{account.email}</> : "…"}</p>
        <div className="page-tools">
          <button type="button" className="link-button" onClick={async () => {
            await authClient.signOut();
            window.location.assign("/entrar");
          }}>sair</button>
        </div>
      </section>
    </main>
  );
}
