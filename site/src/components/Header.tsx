import { useAccount } from "../context/Account";
import { authClient } from "../lib/auth-client";
import { Link, NavLink } from "@/lib/router";
import { useSettings } from "../context/Settings";
import { SoundIcon } from "./icons";
import { ModelMenu } from "./ModelMenu";

const VIEWS = [
  { to: "/", label: "ler", end: true },
  { to: "/historico", label: "histórico" },
  { to: "/despesas", label: "despesas" },
  { to: "/lote", label: "lote" },
  { to: "/definicoes", label: "definições" },
];

function AccountButton() {
  const account = useAccount();
  if (!account) return null;
  return (
    <div className="account">
      <b title={account.email}>{account.name || account.email}</b>
      <button type="button" className="link-button" onClick={async () => {
        await authClient.signOut();
        window.location.assign("/entrar");
      }}>sair</button>
    </div>
  );
}

export function Header() {
  const { items, setItems, sound, toggleSound } = useSettings();
  return (
    <header className="bar">
      <Link className="mark" to="/" aria-label="talão, início">
        <img className="mark-logo" src="/logo.png" alt="" width={40} height={40} />
        <span className="mark-word">talão<span className="mark-dot">.</span></span>
      </Link>
      <nav className="views" aria-label="Vistas">
        {VIEWS.map((view) => (
          <NavLink key={view.to} to={view.to} end={view.end} className={({ isActive }) => (isActive ? "active" : undefined)}>
            {view.label}
          </NavLink>
        ))}
      </nav>
      <div className="bar-tools">
        <button className="sound" type="button" aria-pressed={sound} onClick={toggleSound}
          title={sound ? "Desligar o som da impressora" : "Ligar o som da impressora"}>
          <SoundIcon /><span>som</span>
        </button>
        <label className="switch" title="Ler também os artigos e dar-lhes uma categoria (+5–10 s)">
          <input type="checkbox" checked={items} onChange={(event) => setItems(event.target.checked)} />
          <span className="switch-track" aria-hidden="true" />
          <span>artigos</span>
        </label>
        <ModelMenu />
        <AccountButton />
      </div>
    </header>
  );
}
