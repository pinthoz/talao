import { useAccount } from "../context/Account";
import { authClient } from "../lib/auth-client";
import { Link, NavLink } from "@/lib/router";
import { useEffect, useRef, useState } from "react";
import { useBatch } from "../context/Batch";
import { useSettings } from "../context/Settings";
import { LangSwitch, useT } from "../lib/i18n";
import { SoundIcon, TicketIcon } from "./icons";
import { ModelMenu } from "./ModelMenu";

const VIEWS = [
  { to: "/", label: "ler", end: true },
  { to: "/historico", label: "histórico" },
  { to: "/despesas", label: "despesas" },
  { to: "/lote", label: "lote" },
  { to: "/definicoes", label: "definições" },
];

// The account as the operator's badge: receipts print who served ("Opr: ..."), so
// the person signed in is the till's operator. A dark card in the printer's colour,
// apart from the paper tags; it opens a strip of receipt (the till closing) with
// the account and the stamp that signs out.
function AccountBadge() {
  const account = useAccount();
  const t = useT();
  const [open, setOpen] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const out = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    out.current?.focus();
    const outside = (event: MouseEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("click", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("click", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  if (!account) return null;
  const name = (account.name || account.email.split("@")[0]).trim();
  const first = name.split(/\s+/)[0];
  return (
    <div className="account" ref={root}>
      <button type="button" className="account-badge tool" aria-haspopup="dialog" aria-expanded={open}
        title={account.email} onClick={() => setOpen((on) => !on)}>
        <span className="account-initial" aria-hidden="true">{first.charAt(0).toUpperCase()}</span>
        <span className="account-name">{first}</span>
      </button>
      {open && (
        <div className="select-pop account-pop" role="dialog" aria-label={t("Conta")}>
          <p className="select-title"><span>{t("Fecho de caixa")}</span></p>
          <div className="account-card">
            <span className="account-line"><span>{t("operador")}</span><b>{name}</b></span>
            <span className="account-line stack"><span>{t("email")}</span><b>{account.email}</b></span>
          </div>
          <button ref={out} type="button" className="account-out" disabled={leaving} onClick={async () => {
            setLeaving(true);
            await authClient.signOut();
            window.location.assign("/entrar");
          }}>
            <TicketIcon name="logout" /><span>{leaving ? t("a sair…") : t("sair da conta")}</span>
          </button>
        </div>
      )}
    </div>
  );
}

export function Header() {
  const { items, setItems, sound, toggleSound } = useSettings();
  const t = useT();
  // While a batch has photos left, its tab shows how far it got (it reads in the background).
  const { jobs } = useBatch();
  const finished = jobs.filter((job) => job.state === "done" || job.state === "error").length;
  const batchBusy = jobs.some((job) => job.state === "waiting" || job.state === "reading");
  // On a phone the views and the tools are in a menu: open with the button,
  // closed by picking a view, a tap outside or Escape.
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!menu.current?.contains(target) && !button.current?.contains(target)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("click", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("click", outside); document.removeEventListener("keydown", escape); };
  }, [open]);
  return (
    <header className={`bar${open ? " menu-open" : ""}`}>
      <Link className="mark" to="/" aria-label={t("talão, início")}>
        <img className="mark-logo" src="/logo-80.png" alt="" width={40} height={40} />
        <span className="mark-word">talão<span className="mark-dot">.</span></span>
      </Link>
      <button ref={button} className="menu-toggle tool" type="button" aria-expanded={open} aria-controls="bar-menu"
        aria-label={open ? t("Fechar o menu") : t("Abrir o menu")} onClick={() => setOpen((on) => !on)}>
        <span className="burger" aria-hidden="true"><i /><i /><i /></span>
      </button>
      <div className="bar-menu" id="bar-menu" ref={menu}>
      <nav className="views" aria-label={t("Vistas")}
        onClick={(event) => { if ((event.target as HTMLElement).closest("a")) setOpen(false); }}>
        {VIEWS.map((view, index) => (
          <NavLink key={view.to} to={view.to} end={view.end} className={({ isActive }) => (isActive ? "active" : undefined)}>
            <span className="view-n" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>{t(view.label)}
            {view.to === "/lote" && batchBusy && <span className="view-badge" title={t("o lote continua a ler")}>{finished}/{jobs.length}</span>}
          </NavLink>
        ))}
      </nav>
      <div className="bar-tools">
        <button className="sound tool" type="button" aria-pressed={sound} onClick={toggleSound}
          title={sound ? t("Desligar o som da impressora") : t("Ligar o som da impressora")}>
          <SoundIcon /><span>{t("som")}</span>
        </button>
        <label className="switch tool" title={t("Ler também os artigos e dar-lhes uma categoria (+5–10 s)")}>
          <input type="checkbox" checked={items} onChange={(event) => setItems(event.target.checked)} />
          <span className="switch-track" aria-hidden="true" />
          <span>{t("artigos")}</span>
        </label>
        <LangSwitch />
        <ModelMenu />
        <AccountBadge />
      </div>
      </div>
    </header>
  );
}
