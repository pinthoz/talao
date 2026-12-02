// Settings: how readings are made, the model, your data, and the API.
import { useEffect, useState } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { useT } from "../../lib/i18n";
import type { Health, Storage } from "../../lib/types";
import { usePageState } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const t = useT();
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
      <header className="page-head"><h1>{t("Definições")}</h1></header>

      <section className="panel">
        <h2>{t("leitura")}</h2>
        <label className="setting">
          <input type="checkbox" checked={items} onChange={(event) => setItems(event.target.checked)} />
          <span><b>{t("ler os artigos")}</b><small>{t("as linhas compradas, com categoria; mais 5 a 10 s por fatura")}</small></span>
        </label>
        <label className="setting">
          <input type="checkbox" checked={sound} onChange={toggleSound} />
          <span><b>{t("som da impressora")}</b><small>{t("impressão, rasgão, carimbo e o bip do leitor")}</small></span>
        </label>
      </section>

      <section className="panel">
        <h2>{t("modelo")}</h2>
        <ul className="model-list">
          {status?.models.map((model) => {
            const serving = model.id === status.served;
            return (
              <li key={model.id}>
                <span><b>{model.name}</b><small>{t(model.note)}</small></span>
                {serving ? <span className="tag">{t("a servir")}</span>
                  : <button type="button" className="link-button" disabled={!model.available || !canSwitch}
                      onClick={() => void switchTo(model.id)}>{model.available ? t("usar") : t("em falta")}</button>}
              </li>
            );
          })}
        </ul>
        <p className="muted small">{status?.can_switch ? t("Trocar fecha o llama-server e arranca o escolhido (cerca de 10 s).") : t("Só o computador que corre a app pode trocar de modelo.")}</p>
      </section>

      <section className="panel">
        <h2>{t("os teus dados")}</h2>
        <p>{storage ? <>{t(storage.readings === 1 ? "{n} fatura guardada" : "{n} faturas guardadas", { n: storage.readings })} · {size(storage.bytes)} · <code>{storage.path}</code></> : "…"}</p>
        <p className="muted small">{t("Ficam só neste computador. As fotos guardadas são a versão endireitada, com cerca de 1600 px.")}</p>
        <div className="page-tools">
          <a className="link-button" href={api.exportUrl("json")}>{t("exportar tudo (json)")}</a>
          <a className="link-button" href={api.exportUrl("csv")}>{t("faturas (csv)")}</a>
          <a className="link-button" href={api.exportUrl("items")}>{t("artigos (csv)")}</a>
          <button type="button" className="link-button danger" disabled={!storage?.readings} onClick={async () => {
            if (!storage || !window.confirm(t("Apagar as {n} faturas do histórico, com as fotos? Não dá para desfazer.", { n: storage.readings }))) return;
            await clear();
            toast(t("Histórico apagado"));
          }}>{t("apagar o histórico")}</button>
        </div>
      </section>

      <section className="panel">
        <h2>{t("api")}</h2>
        <p>{t("Outras apps podem ler faturas com")} <code>POST {origin}/v1/extract</code>{health?.api_key_required ? t(" (com a chave de API)") : ""}.</p>
        <pre className="code">curl.exe -F "image=@fatura.jpg" {origin}/v1/extract</pre>
        <div className="page-tools">
          <a className="link-button" href="/docs" target="_blank" rel="noreferrer">{t("documentação interativa")}</a>
          <a className="link-button" href="/v1/openapi.json" target="_blank" rel="noreferrer">openapi.json</a>
        </div>
        <p className="muted small">{t("versão {v}", { v: health?.api_version ?? "?" })} · {t("servidor do modelo")} {health?.model_server === "up" ? t("a servir {name}", { name: health.served_model ?? "?" }) : t("parado")}</p>
      </section>
    </main>
  );
}
