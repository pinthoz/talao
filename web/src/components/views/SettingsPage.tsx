// Settings: how readings are made, the model, your data, and the API.
import { useEffect, useState } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { useT } from "../../lib/i18n";
import type { Health, Storage } from "../../lib/types";
import { TicketIcon } from "../icons";
import { TicketFace, TicketToggle } from "../Ticket";
import { usePageState, useRouteTitle } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const t = useT();
  useRouteTitle(t("Definições"));
  const { items, setItems, sound, toggleSound } = useSettings();
  const { status, reading, switchTo } = useServer();
  const { version, clear, refresh } = useArchive();
  const [storage, setStorage] = useState<Storage | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [repeated, setRepeated] = useState(0);

  useEffect(() => { api.getStorage().then(setStorage).catch(() => setStorage(null)); }, [version]);
  useEffect(() => { api.getDuplicates().then((result) => setRepeated(result.count)).catch(() => setRepeated(0)); }, [version]);
  useEffect(() => { api.getHealth().then(setHealth).catch(() => setHealth(null)); }, []);

  const canSwitch = Boolean(status?.can_switch && !status.switching && !status.busy && !reading);
  const origin = window.location.origin;

  return (
    <main className="page settings">
      <header className="page-head"><h1 tabIndex={-1}>{t("Definições")}</h1></header>

      <section className="panel">
        <h2>{t("leitura")}</h2>
        <div className="ticket-row stack">
          <TicketToggle icon="lines" title={t("ler os artigos")} hint={t("as linhas compradas, com categoria; mais 5 a 10 s por fatura")}
            checked={items} onChange={setItems} />
          <TicketToggle icon="sound" title={t("som da impressora")} hint={t("impressão, rasgão, carimbo e o bip do leitor")}
            checked={sound} onChange={toggleSound} />
        </div>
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
                  : <span className="ticket-row inline">
                      <button type="button" className="ticket quiet" disabled={!model.available || !canSwitch}
                        onClick={() => void switchTo(model.id)}><TicketIcon name="swap" />{model.available ? t("usar") : t("em falta")}</button>
                    </span>}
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
        {repeated > 0 && (
          <p className="muted small">{t(repeated === 1 ? "{n} leitura repetida não conta nas listas nem nas despesas." : "{n} leituras repetidas não contam nas listas nem nas despesas.", { n: repeated })}</p>
        )}
        <div className="ticket-row">
          <a className="ticket hot" href={api.exportUrl("json")}><TicketFace icon="json" kicker="json">{t("exportar tudo")}</TicketFace></a>
          <a className="ticket" href={api.exportUrl("csv")}><TicketFace icon="download" kicker="csv">{t("faturas")}</TicketFace></a>
          <a className="ticket" href={api.exportUrl("items")}><TicketFace icon="lines" kicker="csv">{t("artigos")}</TicketFace></a>
          <button type="button" className="ticket quiet danger" disabled={!storage?.readings} onClick={async () => {
            if (!storage || !window.confirm(t("Apagar as {n} faturas do histórico, com as fotos? Não dá para desfazer.", { n: storage.readings }))) return;
            try {
              await clear();
              toast(t("Histórico apagado"));
            } catch (error) {
              toast(error instanceof Error ? error.message : t("Não consegui apagar."), "error");
            }
          }}><TicketIcon name="clear" />{t("apagar o histórico")}</button>
          {repeated > 0 && (
            <button type="button" className="ticket quiet" onClick={async () => {
              if (!window.confirm(t("Apagar as {n} leituras repetidas, com as fotos? A fatura original fica.", { n: repeated }))) return;
              try {
                await api.deleteDuplicates();
                await refresh();
                toast(t("Repetidas apagadas"));
              } catch (error) {
                toast(error instanceof Error ? error.message : t("Não consegui apagar."), "error");
              }
            }}><TicketIcon name="close" />{t("apagar repetidas")}</button>
          )}
        </div>
      </section>

      <section className="panel">
        <h2>{t("api")}</h2>
        <p>{t("Outras apps podem ler faturas com")} <code>POST {origin}/v1/extract</code>{health?.api_key_required ? t(" (com a chave de API)") : ""}.</p>
        <pre className="code">curl.exe -F "image=@fatura.jpg" {origin}/v1/extract</pre>
        <div className="ticket-row">
          <a className="ticket" href="/docs" target="_blank" rel="noreferrer"><TicketFace icon="book" kicker="api">{t("documentação interativa")}</TicketFace></a>
          <a className="ticket" href="/v1/openapi.json" target="_blank" rel="noreferrer"><TicketFace icon="code" kicker="api">openapi.json</TicketFace></a>
        </div>
        <p className="muted small">{t("versão {v}", { v: health?.api_version ?? "?" })} · {t("servidor do modelo")} {health?.model_server === "up" ? t("a servir {name}", { name: health.served_model ?? "?" }) : t("parado")}</p>
      </section>
    </main>
  );
}
