// The model button in the header: shows the served model; switching closes
// llama-server and starts the chosen one (only from the computer running the app).
import { useEffect, useRef, useState } from "react";
import { useServer } from "../context/Server";
import { useT } from "../lib/i18n";
import { TicketIcon } from "./icons";

export function ModelMenu() {
  const { status, appDown, served, reading, switchTo } = useServer();
  const [open, setOpen] = useState(false);
  const t = useT();
  const root = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLUListElement>(null);
  // Up and Down move between the models that can be chosen.
  const arrows = (event: React.KeyboardEvent) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const buttons = [...(menu.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const now = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const next = event.key === "ArrowDown" ? Math.min(buttons.length - 1, now + 1) : Math.max(0, now - 1);
    event.preventDefault();
    buttons[next]?.focus();
  };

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
        <div className="select-pop model-pop" role="dialog" aria-label={t("Modelo")} onKeyDown={arrows}>
          <p className="select-title"><span>{t("Modelo")}</span></p>
          <ul className="select-list" role="listbox" aria-label={t("Modelo")} ref={menu}>
            {status.models.map((model) => {
              const serving = model.id === status.served;
              return (
                <li key={model.id} role="presentation">
                  <button type="button" role="option" aria-selected={serving} className={`select-option model-option${serving ? " sel" : ""}`}
                    disabled={!model.available || (!serving && !canSwitch)}
                    onClick={() => { setOpen(false); void switchTo(model.id); }}>
                    <span className="model-name">{model.name}</span>
                    <span className="model-state">
                      {serving ? <><span className="tag">{t("a servir")}</span><span className="select-stamp" aria-hidden="true"><TicketIcon name="check" /></span></>
                        : model.available ? "" : <span className="tag">{t("em falta")}</span>}
                    </span>
                    <span className="model-note">{t(model.note)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="select-foot">
            {status.can_switch
              ? t("trocar fecha o llama-server e arranca o escolhido (~1 min)")
              : t("o modelo troca-se no computador que o corre (app local, porta 8790)")}
          </p>
        </div>
      )}
    </div>
  );
}
