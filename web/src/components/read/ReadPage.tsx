// Reading one invoice: drop, paste or pick a photo; the scanner reads it; the
// printer prints the result; corrections are saved to the archive.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { copyJson, downloadCsv } from "../../lib/exports";
import { ACCEPTED_TYPES, MAX_IMAGE_BYTES, prefersReducedMotion, seconds, turnLabel } from "../../lib/format";
import { isLandscape, makePhoto, makeThumb, uprightPhotoUrl } from "../../lib/image";
import { useT } from "../../lib/i18n";
import { sound } from "../../lib/sound";
import type { ReadState, Reading } from "../../lib/types";
import { useNavigate } from "react-router-dom";
import { useDebouncedEdit } from "./useDebouncedEdit";
import { CameraIcon } from "../icons";
import { Archive } from "./Archive";
import { HowItWorks } from "./HowItWorks";
import { ReceiptEnd } from "./ReceiptEnd";
import { DropZone } from "./DropZone";
import { PaperTable } from "./PaperTable";
import { Photo } from "./Photo";
import { Printer } from "./Printer";
import { Slip } from "./Slip";

interface Shown { src: string; caption: ReactNode }

export function ReadPage() {
  const toast = useToast();
  const t = useT();
  const { items: withItems } = useSettings();
  const { status, served, setReading, refresh } = useServer();
  const { keep } = useArchive();
  const navigate = useNavigate();

  const [state, setState] = useState<ReadState>("empty");
  // The line above the printer, kept as a function so it follows a language switch.
  const [line, setLineRender] = useState<(() => ReactNode) | null>(null);
  const setLine = useCallback((render: (() => ReactNode) | null) => setLineRender(() => render), []);
  const [photo, setPhoto] = useState<Shown | null>(null);
  const [current, setCurrent] = useState<Reading | null>(null);
  const [printKey, setPrintKey] = useState(0);
  const [printed, setPrinted] = useState(false);
  const objectUrl = useRef<string | null>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  // The stylesheet reads the page's state from <body data-state>.
  useEffect(() => {
    document.body.dataset.state = state;
    setReading(state === "reading");
    if (state === "reading") sound.beep();
  }, [state, setReading]);
  useEffect(() => () => { document.body.dataset.state = "empty"; setReading(false); }, [setReading]);

  const showPhoto = useCallback((src: string, caption: ReactNode) => {
    if (objectUrl.current && objectUrl.current !== src) URL.revokeObjectURL(objectUrl.current);
    objectUrl.current = src.startsWith("blob:") ? src : null;
    setPhoto({ src, caption });
  }, []);
  useEffect(() => () => { if (objectUrl.current) URL.revokeObjectURL(objectUrl.current); }, []);

  const print = useCallback((reading: Reading) => {
    setCurrent(reading);
    setPrinted(false);
    setPrintKey((key) => key + 1);
  }, []);

  const readFile = useCallback(async (file: File | undefined) => {
    if (!file) return;
    if (stateRef.current === "reading" || status?.switching) { toast(t("Espera que acabe.")); return; }
    if (!ACCEPTED_TYPES.includes(file.type)) { toast(t("Usa uma foto JPG, PNG ou WebP.")); return; }
    if (file.size > MAX_IMAGE_BYTES) { toast(t("A imagem tem mais de 25 MB.")); return; }
    const name = file.name || t("imagem colada");
    showPhoto(URL.createObjectURL(file), <><span>{name}</span><span>{Math.round(file.size / 1024)} KB</span></>);
    setCurrent(null);
    setState("reading");
    const started = performance.now();
    // The server turns a landscape photo upright before reading it.
    const landscape = await isLandscape(file);
    const tick = () => {
      const elapsed = (performance.now() - started) / 1000;
      setLine(() => <>
        {landscape ? t("foto na horizontal: a endireitar · ") : ""}{withItems ? t("a ler campos e artigos com") : t("a ler com")} <b>{served?.name ?? t("o modelo")}</b> · {seconds(elapsed)}
      </>);
    };
    tick();
    const timer = window.setInterval(tick, 100);
    try {
      const result = await api.extract(file, withItems);
      const reading: Reading = {
        id: `${Date.now()}`, when: new Date().toISOString(), name,
        thumb: await makeThumb(file, result.rotation), ...result,
      };
      if (result.rotation) {
        const upright = await uprightPhotoUrl(file, result.rotation);
        if (upright) showPhoto(upright, <><span>{name}</span><span>{t("endireitada · {turn}", { turn: turnLabel(result.rotation) })}</span></>);
      }
      window.clearInterval(timer);
      setState("done");
      setLine(() => <>
        {t("lido em")} <b>{seconds(result.seconds.total)}</b>
        {result.rotation === 180 ? t(" · estava de pernas para o ar, endireitei-a") : result.rotation ? t(" · estava deitada, endireitei-a") : ""}
      </>);
      print(reading);
      void makePhoto(file, result.rotation).then((photo) => keep(reading, photo || undefined));
    } catch (error) {
      window.clearInterval(timer);
      setState("error");
      const message = error instanceof Error ? error.message : "";
      setLine(() => <span className="err">{message || t("Erro ao ler a fatura.")}</span>);
      void refresh();
    }
  }, [status?.switching, served, withItems, toast, t, showPhoto, print, keep, refresh, setLine]);

  // Drop anywhere on the page, or paste an image.
  const read = useRef(readFile);
  read.current = readFile;
  useEffect(() => {
    let depth = 0;
    const enter = (event: DragEvent) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      depth += 1;
      document.body.classList.add("dragging");
    };
    const leave = () => { depth = Math.max(0, depth - 1); if (!depth) document.body.classList.remove("dragging"); };
    const over = (event: DragEvent) => event.preventDefault();
    const drop = (event: DragEvent) => {
      event.preventDefault();
      depth = 0;
      document.body.classList.remove("dragging");
      void read.current(event.dataTransfer?.files?.[0]);
    };
    const paste = (event: ClipboardEvent) => {
      if ((event.target as HTMLElement | null)?.closest?.("[contenteditable]")) return;
      const file = [...(event.clipboardData?.files ?? [])].find((item) => item.type.startsWith("image/"));
      if (file) void read.current(file);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
      document.body.classList.remove("dragging");
    };
  }, []);

  const edit = useDebouncedEdit(setCurrent, keep);

  // The next invoice: straight to the file picker (the camera on a phone), from the
  // finished slip or after an error; always in sight at the bottom of the screen.
  const showNext = (state === "done" && printed) || state === "error";
  const readNext = (file: File | undefined) => {
    if (!file) return;
    window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
    void readFile(file);
  };
  const next = showNext ? (
    <div className="next">
      <input type="file" id="nextInput" className="visually-hidden" accept="image/jpeg,image/png,image/webp"
        aria-label={t("Ler outra fatura: escolher a foto")}
        onChange={(event) => { readNext(event.target.files?.[0]); event.target.value = ""; }} />
      <label className="next-button" htmlFor="nextInput" title={t("Também podes largar a foto em qualquer lado, ou colar com Ctrl+V")}>
        <span className="next-stub"><CameraIcon /></span>
        <span className="next-text">
          <small>{state === "error" ? t("não deu · outra vez") : t("próxima")}</small>
          <span className="only-mouse">{state === "error" ? t("tentar outra foto") : t("ler outra fatura")}</span>
          <span className="only-touch">{state === "error" ? t("tirar outra foto") : t("fotografar outra")}</span>
        </span>
      </label>
      {current && state === "done" && (
        <div className="next-tools">
          <button type="button" onClick={() => void copyJson(current).then(() => toast(t("JSON copiado")))}>{t("copiar json")}</button>
          <button type="button" onClick={() => downloadCsv(current)}>{t("descarregar csv")}</button>
        </div>
      )}
    </div>
  ) : null;

  return (
    <>
      <main className="desk">
        <section className="stage">
          <PaperTable active={state === "empty"} />
          <DropZone onFile={(file) => void readFile(file)} />
          {photo && state !== "empty" && <Photo src={photo.src} caption={photo.caption} state={state} action={next} />}
        </section>
        <aside className="out" aria-live="polite">
          <p className="status">{line?.()}</p>
          <Printer />
          <div className="feed">
            {current && (
              <Slip key={current.id} reading={current} printKey={printKey} onEdit={edit}
                onPrinted={() => setPrinted(true)} />
            )}
          </div>
        </aside>
      </main>
      {/* Before the first reading: how it goes; after one: the latest readings. */}
      {state === "empty" ? <><HowItWorks /><ReceiptEnd /></>
        : <Archive onOpen={(entry) => navigate(`/historico/${encodeURIComponent(entry.id)}`)} disabled={state === "reading"} />}
    </>
  );
}
