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
import { usePageState } from "./usePageState";

const size = (bytes: number) =>
  bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB` : `${Math.round(bytes / 1024)} KB`;

export function SettingsPage() {
  usePageState();
  const toast = useToast();
  const t = useT();
  const account = useAccount();
  const { items, setItems, sound, toggleSound } = useSettings();
  const { status, served } = useServer();
  const { version, clear } = useArchive();
  const [storage, setStorage] = useState<Storage | null>(null);

  useEffect(() => { api.getStorage().then(setStorage).catch(() => setStorage(null)); }, [version]);

  const computer = !status ? "…" : status.reachable === false ? t("desligado")
    : status.server_running ? t("ligado, a servir {name}", { name: served?.name ?? status.served ?? t("um modelo") }) : t("ligado, mas sem modelo a correr");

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
        <h2>{t("computador do modelo")}</h2>
        <p>{computer}</p>
        <p className="muted small">
          {t("As faturas são lidas no computador que corre a talão, através de um túnel seguro. Para o ligar, corre lá")}{" "}
          <code>.\scripts\tunnel.ps1</code>{t(". O modelo escolhe-se na app local desse computador (porta 8790).")}
        </p>
      </section>

      <section className="panel">
        <h2>{t("os teus dados")}</h2>
        <p>{storage ? <>{t(storage.readings === 1 ? "{n} fatura guardada" : "{n} faturas guardadas", { n: storage.readings })} · {size(storage.bytes)}</> : "…"}</p>
        <p className="muted small">{t("Ficam na tua conta; mais ninguém os vê. As fotos guardadas são a versão endireitada, com cerca de 1600 px.")}</p>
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
        <h2>{t("conta")}</h2>
        <p>{account ? <>{account.name && <>{account.name} · </>}{account.email}</> : "…"}</p>
        <div className="page-tools">
          <button type="button" className="link-button" onClick={async () => {
            await authClient.signOut();
            window.location.assign("/entrar");
          }}>{t("sair")}</button>
        </div>
      </section>
    </main>
  );
}
