// Settings: how readings are made, the model's computer, your data, your account.
import { useEffect, useState } from "react";
import { useAccount } from "../../context/Account";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { authClient } from "../../lib/auth-client";
import { useT } from "../../lib/i18n";
import type { Storage } from "../../lib/types";
import { TicketIcon } from "../icons";
import { TicketFace, TicketToggle } from "../Ticket";
import { usePageState, useRouteTitle } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;
/** 12.34 MB -> "12,3"; 100 MB -> "100". */
const megabytes = (bytes: number) => (bytes / 1024 / 1024).toFixed(1).replace(/\.0$/, "").replace(".", ",");
/** From this share of the account's space on, the page says how to free some. */
const NEARLY_FULL = 0.9;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const t = useT();
  useRouteTitle(t("Definições"));
  const account = useAccount();
  const { items, setItems, sound, toggleSound } = useSettings();
  const { status, served } = useServer();
  const { version, clear, refresh } = useArchive();
  const [storage, setStorage] = useState<Storage | null>(null);

  useEffect(() => { api.getStorage().then(setStorage).catch(() => setStorage(null)); }, [version]);
  const [repeated, setRepeated] = useState(0);
  useEffect(() => { api.getDuplicates().then((result) => setRepeated(result.count)).catch(() => setRepeated(0)); }, [version]);

  // The account's space (quota_bytes), when the site says it.
  const quota = (storage as (Storage & { quota_bytes?: number }) | null)?.quota_bytes ?? 0;
  const nearlyFull = Boolean(storage && quota && storage.bytes >= quota * NEARLY_FULL);

  const computer = !status ? "…" : status.reachable === false ? t("desligado")
    : status.server_running ? t("ligado, a servir {name}", { name: served?.name ?? status.served ?? t("um modelo") }) : t("ligado, mas sem modelo a correr");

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
        <h2>{t("computador do modelo")}</h2>
        <p>{computer}</p>
        <p className="muted small">
          {t("As faturas são lidas no computador que corre a talão, através de um túnel seguro. Para o ligar, corre lá")}{" "}
          <code>.\scripts\tunnel.ps1</code>{t(". O modelo escolhe-se na app local desse computador (porta 8790).")}
        </p>
      </section>

      <section className="panel">
        <h2>{t("os teus dados")}</h2>
        <p>{storage ? <>{t(storage.readings === 1 ? "{n} fatura guardada" : "{n} faturas guardadas", { n: storage.readings })} · {quota
          ? t("{used} de {quota} MB", { used: megabytes(storage.bytes), quota: megabytes(quota) }) : size(storage.bytes)}</> : "…"}</p>
        {nearlyFull && (
          <p className="err small">{repeated > 0 ? t("Quase sem espaço: «apagar repetidas», aqui em baixo, liberta algum.")
            : t("Quase sem espaço: apaga faturas antigas no histórico para poderes guardar novas.")}</p>
        )}
        <p className="muted small">{t("Ficam na tua conta; mais ninguém os vê. As fotos guardadas são a versão endireitada, com cerca de 1600 px.")}</p>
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
        <h2>{t("conta")}</h2>
        <p>{account ? <>{account.name && <>{account.name} · </>}{account.email}</> : "…"}</p>
        <div className="ticket-row">
          <button type="button" className="ticket quiet" onClick={async () => {
            await authClient.signOut();
            window.location.assign("/entrar");
          }}><TicketIcon name="logout" />{t("sair")}</button>
        </div>
      </section>
    </main>
  );
}
