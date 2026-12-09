// One reading from the history: its photo (with the loupe), the printed slip
// (editable, saved as you type), and copy, CSV and delete.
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
import { usePageState } from "./usePageState";

export function ReadingPage() {
  usePageState("done");
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const t = useT();
  const { keep, remove } = useArchive();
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

  if (error) {
    return <main className="page"><p className="err">{error}</p><Link to="/historico">{t("← voltar ao histórico")}</Link></main>;
  }
  if (!reading) return <main className="page"><p className="muted">{t("a abrir…")}</p></main>;

  const src = reading.has_photo ? api.photoUrl(reading.id) : api.thumbSrc(reading);
  return (
    <main className="desk">
      <section className="stage">
        {src ? <Photo src={src} state="done" caption={<><span>{reading.name}</span><span>{t("lida a {day}", { day: dayLabel(reading.when.slice(0, 10)) })}</span></>} />
          : <div className="no-photo"><p>{t("Sem foto guardada.")}</p><small>{t("As faturas lidas antes do histórico guardavam só os dados.")}</small></div>}
      </section>
      <aside className="out">
        <p className="status"><Link to="/historico">{t("← histórico")}</Link> · {t("lida com")} <b>{reading.model?.name ?? "?"}</b>{reading.seconds?.total ? t(" em {s}", { s: seconds(reading.seconds.total) }) : ""}</p>
        <Printer />
        <div className="feed">
          <Slip key={reading.id} reading={reading} printKey={1} onEdit={edit} onPrinted={() => setPrinted(true)} />
        </div>
        {printed && (
          <nav className="actions">
            <button type="button" onClick={() => void copyJson(reading).then(() => toast(t("JSON copiado")))}>{t("copiar json")}</button>
            <button type="button" onClick={() => downloadCsv(reading)}>{t("descarregar csv")}</button>
            <button type="button" onClick={async () => {
              if (!window.confirm(t("Apagar a fatura de {company} do histórico?", { company: reading.fields.company || t("emitente desconhecido") }))) return;
              edit.cancel(); // an edit saved after the delete would bring the reading back
              if (await remove(reading.id)) { toast(t("Fatura apagada")); navigate("/historico"); }
            }}>{t("apagar")}</button>
          </nav>
        )}
      </aside>
    </main>
  );
}
