// Settings: how readings are made, the model, your data, and the API.
import { useEffect, useState } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import type { Health, Storage } from "../../lib/types";
import { usePageState } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const { items, setItems, sound, toggleSound } = useSettings();
  const { status, reading, switchTo } = useServer();
  const { version, clear } = useArchive();
  const [storage, setStorage] = useState<Storage | null>(null);
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => { api.getStorage().then(setStorage).catch(() => setStorage(null)); }, [version]);
  useEffect(() => { api.getHealth().then(setHealth).catch(() => setHealth(null)); }, []);

  const canSwitch = Boolean(status?.can_switch && !status.switching && !status.busy && !reading);
  const origin = window.location.origin;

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
        <h2>modelo</h2>
        <ul className="model-list">
          {status?.models.map((model) => {
            const serving = model.id === status.served;
            return (
              <li key={model.id}>
                <span><b>{model.name}</b><small>{model.note}</small></span>
                {serving ? <span className="tag">a servir</span>
                  : <button type="button" className="link-button" disabled={!model.available || !canSwitch}
                      onClick={() => void switchTo(model.id)}>{model.available ? "usar" : "em falta"}</button>}
              </li>
            );
          })}
        </ul>
        <p className="muted small">{status?.can_switch ? "Trocar fecha o llama-server e arranca o escolhido (cerca de 10 s)." : "Só o computador que corre a app pode trocar de modelo."}</p>
      </section>

      <section className="panel">
        <h2>os teus dados</h2>
        <p>{storage ? <>{storage.readings} faturas guardadas · {size(storage.bytes)} · <code>{storage.path}</code></> : "…"}</p>
        <p className="muted small">Ficam só neste computador. As fotos guardadas são a versão endireitada, com cerca de 1600 px.</p>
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
        <h2>api</h2>
        <p>Outras apps podem ler faturas com <code>POST {origin}/v1/extract</code>{health?.api_key_required ? " (com a chave de API)" : ""}.</p>
        <pre className="code">curl.exe -F "image=@fatura.jpg" {origin}/v1/extract</pre>
        <div className="page-tools">
          <a className="link-button" href="/docs" target="_blank" rel="noreferrer">documentação interativa</a>
          <a className="link-button" href="/v1/openapi.json" target="_blank" rel="noreferrer">openapi.json</a>
        </div>
        <p className="muted small">versão {health?.api_version ?? "?"} · servidor do modelo {health?.model_server === "up" ? `a servir ${health.served_model}` : "parado"}</p>
      </section>
    </main>
  );
}
