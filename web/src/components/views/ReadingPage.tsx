// One reading from the history: its photo (with the loupe), the printed slip
// (editable, saved as you type), and copy, CSV and delete (with a few seconds to undo).
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { copyJson, downloadCsv } from "../../lib/exports";
import { dayLabel, seconds } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { Reading } from "../../lib/types";
import { Photo } from "../read/Photo";
import { Printer } from "../read/Printer";
import { Slip } from "../read/Slip";
import { useDebouncedEdit } from "../read/useDebouncedEdit";
import { usePageState, useRouteTitle } from "./usePageState";

/** How long "desfazer" is offered before a deleted reading is really deleted. */
const UNDO_MS = 6000;

export function ReadingPage() {
  usePageState("done");
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const t = useT();
  const { keep, removeLater } = useArchive();
  const [reading, setReading] = useState<Reading | null>(null);
  const [error, setError] = useState("");
  const [printed, setPrinted] = useState(false);

  useEffect(() => {
    let live = true;
    setReading(null);
    setError("");
    setPrinted(false);
    api.getReading(id)
      .then((found) => { if (live) setReading(found); })
      .catch((failure: Error) => { if (live) setError(failure.message); });
    return () => { live = false; };
  }, [id]);

  const save = useCallback((updated: Reading) => keep(updated), [keep]);
  const edit = useDebouncedEdit(setReading, save);
  const company = reading?.fields.company || "";
  useRouteTitle(reading ? (company ? t("Fatura de {company}", { company }) : t("Fatura")) : "");

  if (error) {
    return <main className="page"><p className="err">{error}</p><Link to="/historico">{t("← voltar ao histórico")}</Link></main>;
  }
  if (!reading) return <main className="page"><p className="muted">{t("a abrir…")}</p></main>;

  const src = reading.has_photo ? api.photoUrl(reading.id) : api.thumbSrc(reading);
  const remove = () => {
    // Back to the history at once, without it; it is deleted UNDO_MS later,
    // unless undone (an edit not saved yet is saved on the way out, well before).
    let undo = () => {};
    const close = toast(t("Fatura apagada"), { duration: 0, action: { label: t("desfazer"), run: () => undo() } });
    undo = removeLater(reading.id, UNDO_MS, close);
    navigate("/historico");
  };
  const buttons = <>
    <button type="button" onClick={() => void copyJson(reading).then(() => toast(t("JSON copiado")))}>{t("copiar json")}</button>
    <button type="button" onClick={() => downloadCsv(reading)}>{t("descarregar csv")}</button>
    <button type="button" className="tool-delete" onClick={remove}>{t("apagar")}</button>
  </>;
  // On the photo's top-left corner, as small stubs (like the next invoice's on the
  // reading view); under the slip when there is no photo.
  const tools = printed ? <div className="next"><div className="next-tools reading-tools">{buttons}</div></div> : null;
  return (
    <main className="desk">
      <h1 className="visually-hidden" tabIndex={-1}>{company ? t("Fatura de {company}", { company }) : t("Fatura")}</h1>
      <section className="stage">
        {src ? <Photo src={src} state="done" action={tools} caption={<><span>{reading.name}</span><span>{t("lida a {day}", { day: dayLabel(reading.when.slice(0, 10)) })}</span></>} />
          : <div className="no-photo"><p>{t("Sem foto guardada.")}</p><small>{t("As faturas lidas antes do histórico guardavam só os dados.")}</small></div>}
      </section>
      <aside className="out">
        <p className="status"><Link to="/historico">{t("← histórico")}</Link> · {t("lida com")} <b>{reading.model?.name ?? "?"}</b>{reading.seconds?.total ? t(" em {s}", { s: seconds(reading.seconds.total) }) : ""}</p>
        <Printer />
        <div className="feed">
          <Slip key={reading.id} reading={reading} printKey={1} onEdit={edit} onPrinted={() => setPrinted(true)} />
        </div>
        {printed && !src && <nav className="actions">{buttons}</nav>}
      </aside>
    </main>
  );
}
