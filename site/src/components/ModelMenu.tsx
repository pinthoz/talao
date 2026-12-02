// The model button in the header: shows the served model; switching closes
// llama-server and starts the chosen one (only from the computer running the app).
import { useEffect, useRef, useState } from "react";
import { useServer } from "../context/Server";
import { useT } from "../lib/i18n";

export function ModelMenu() {
  const { status, appDown, served, reading, switchTo } = useServer();
  const [open, setOpen] = useState(false);
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    const outside = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("click", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("click", outside); document.removeEventListener("keydown", escape); };
  }, [open]);

  useEffect(() => { if (reading) setOpen(false); }, [reading]);

  const label = appDown ? t("sem ligação") : !status ? "…" : status.reachable === false ? t("PC desligado") : status.switching ? t("a carregar {name}…", { name: status.switching })
    : served ? served.name : status.server_running ? t("modelo desconhecido") : t("servidor parado");
  const canSwitch = Boolean(status?.can_switch && !status.switching && !status.busy && !reading);

  return (
    <div className="model" ref={root}>
      <button className="model-button tool" type="button" aria-haspopup="listbox" aria-expanded={open}
        title={served ? t(served.note) : t("Escolhe um modelo para o arrancar")}
        onClick={() => status && setOpen((o) => !o)}>
        <i className="dot" aria-hidden="true" /><span>{label}</span><span className="caret" aria-hidden="true">↓</span>
      </button>
      {open && status && (
        <ul className="menu" role="listbox" aria-label={t("Modelo")} ref={menu}>
          {status.models.map((model) => {
            const serving = model.id === status.served;
            return (
              <li key={model.id}>
                <button type="button" role="option" aria-selected={serving}
                  disabled={!model.available || (!serving && !canSwitch)}
                  onClick={() => { setOpen(false); void switchTo(model.id); }}>
                  <span className="name">{model.name}</span>
                  <span className="tag">{serving ? t("a servir") : model.available ? "" : t("em falta")}</span>
                  <span className="note">{t(model.note)}</span>
                </button>
              </li>
            );
          })}
          <li className="foot">
            {status.can_switch
              ? t("trocar fecha o llama-server e arranca o escolhido (~1 min)")
              : t("o modelo troca-se no computador que o corre (app local, porta 8790)")}
          </li>
        </ul>
      )}
    </div>
  );
}
