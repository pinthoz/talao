// The foot of every page: a "cut here" line, as on a receipt, then the name,
// the API docs as a small orange slip (local app only), the model and the year.
import { useServer } from "../context/Server";
import { useT } from "../lib/i18n";
import { Link } from "react-router-dom";

// The local app serves its API docs at /docs; the site does not.
const API_DOCS = true;

function Scissors() {
  return (
    <svg className="scissors" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="6" cy="6" r="3" /><circle cx="6" cy="18" r="3" />
      <path d="M8.2 7.8 20 18M8.2 16.2 20 6" />
    </svg>
  );
}

export function Footer() {
  const t = useT();
  const { served } = useServer();
  return (
    <footer className="site-foot">
      <div className="cut-line" aria-hidden="true">
        <Scissors />
        <span>{t("corte aqui")}</span>
      </div>
      <div className="foot-row">
        <div className="foot-brand">
          <Link to="/" className="foot-mark">talão<span>.</span></Link>
          <p>{t("Faturas e talões, lidos por ti.")}</p>
        </div>
        <div className="foot-meta">
          <p>
            {t("modelo")} <b>{served?.name ?? "—"}</b> · © {new Date().getFullYear()} talão · by{" "}
            <a className="foot-author" href="https://github.com/pinthoz" target="_blank" rel="noreferrer">pinthoz</a>
          </p>
          {API_DOCS && (
            <a className="api-slip" href="/docs" target="_blank" rel="noreferrer">
              <small>api</small>
              <span>{t("documentação")} <i aria-hidden="true">→</i></span>
            </a>
          )}
        </div>
      </div>
    </footer>
  );
}
