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
import { takeHandedOver } from "../../lib/handover";
import { asJpeg, isHeif } from "../../lib/heic";
import { useTouch } from "../../lib/pointer";
import { openPhoto } from "../../lib/image";
import { useT } from "../../lib/i18n";
import { sound } from "../../lib/sound";
import type { ReadState, Reading, ServerStatus } from "../../lib/types";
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

/** The model cannot read now: its server is not running or (on the site) the
 *  computer that runs it cannot be reached. Not while it switches models. */
const modelDown = (status: ServerStatus | null) =>
  Boolean(status && !status.switching && (status.reachable === false || !status.server_running));

/** The seconds since `started`, ticking: only this re-renders every 100 ms. */
function Elapsed({ started }: { started: number }) {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 100);
    return () => window.clearInterval(timer);
  }, []);
  return <>{seconds(Math.max(0, now - started) / 1000)}</>;
}

export function ReadPage() {
  const toast = useToast();
  const t = useT();
  const { items: withItems } = useSettings();
  const { status, served, acquireReading, refresh } = useServer();
  const { keep } = useArchive();
  const navigate = useNavigate();

  const [state, setState] = useState<ReadState>("empty");
  // The line above the printer, kept as a function so it follows a language switch.
  const [line, setLineRender] = useState<(() => ReactNode) | null>(null);
  const setLine = useCallback((render: (() => ReactNode) | null) => setLineRender(() => render), []);
  // What a screen reader hears: a short line when a reading starts and ends (not the ticking timer).
  const [announce, setAnnounce] = useState("");
  const [photo, setPhoto] = useState<Shown | null>(null);
  const [current, setCurrent] = useState<Reading | null>(null);
  const [printKey, setPrintKey] = useState(0);
  const [printed, setPrinted] = useState(false);
  const objectUrl = useRef<string | null>(null);
  const alive = useRef(true);
  const stateRef = useRef(state);
  // A HEIC photo being turned into JPEG, before the reading starts.
  const converting = useRef(false);
  // The last photo given, for "tentar de novo" after an error.
  const lastFile = useRef<File | null>(null);
  stateRef.current = state;
  const edit = useDebouncedEdit(setCurrent, keep);
  const saveNew = edit.save;
  const touch = useTouch();

  // The stylesheet reads the page's state from <body data-state>.
  useEffect(() => {
    document.body.dataset.state = state;
    if (state === "reading") sound.beep();
  }, [state]);
  useEffect(() => () => { document.body.dataset.state = "empty"; }, []);
  // No switching models while this page reads (the batch holds its own count).
  useEffect(() => (state === "reading" ? acquireReading() : undefined), [state, acquireReading]);

  const showPhoto = useCallback((src: string, caption: ReactNode) => {
    // A reading that ends after the page closed: nothing to show it in.
    if (!alive.current) { if (src.startsWith("blob:")) URL.revokeObjectURL(src); return; }
    if (objectUrl.current && objectUrl.current !== src) URL.revokeObjectURL(objectUrl.current);
    objectUrl.current = src.startsWith("blob:") ? src : null;
    setPhoto({ src, caption });
  }, []);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
      objectUrl.current = null;
    };
  }, []);

  const print = useCallback((reading: Reading) => {
    setCurrent(reading);
    setPrinted(false);
    setPrintKey((key) => key + 1);
  }, []);

  const readFile = useCallback(async (picked: File | undefined) => {
    if (!picked) return;
    if (stateRef.current === "reading" || converting.current || status?.switching) { toast(t("Espera que acabe.")); return; }
    if (picked.size > MAX_IMAGE_BYTES) { toast(t("A imagem tem mais de 25 MB."), "error"); return; }
    let file = picked;
    if (await isHeif(picked)) {
      converting.current = true;
      setAnnounce(t("A converter a foto HEIC…"));
      toast(t("A converter a foto HEIC…"));
      try {
        const jpeg = await asJpeg(picked);
        if (!jpeg) { toast(t("Não consegui abrir esta foto HEIC. Tira outra, ou guarda-a como JPG."), "error"); return; }
        file = jpeg;
      } finally {
        converting.current = false;
      }
    }
    if (!ACCEPTED_TYPES.includes(file.type)) { toast(t("Usa uma foto JPG, PNG ou WebP."), "error"); return; }
    if (file.size > MAX_IMAGE_BYTES) { toast(t("A imagem tem mais de 25 MB."), "error"); return; }
    lastFile.current = picked;
    const name = file.name || t("imagem colada");
    const caption = <><span>{name}</span><span>{Math.round(file.size / 1024)} KB</span></>;
    // The model is off (as last polled, and still so now): no scanner, just say so.
    if (modelDown(status)) {
      converting.current = true; // no second photo while this is asked
      const now = await api.getStatus().catch(() => null).finally(() => { converting.current = false; });
      if (now) void refresh();
      if (now && modelDown(now)) {
        showPhoto(URL.createObjectURL(file), caption);
        setCurrent(null);
        setState("error");
        stateRef.current = "error";
        setLine(() => <span className="err">{t("o modelo não está ligado · liga-o e tenta de novo")}</span>);
        setAnnounce(t("o modelo não está ligado · liga-o e tenta de novo"));
        return;
      }
    }
    showPhoto(URL.createObjectURL(file), caption);
    setCurrent(null);
    setState("reading");
    stateRef.current = "reading";
    setAnnounce(t("A ler a fatura…"));
    const started = performance.now();
    // The server turns a landscape photo upright before reading it.
    const readingLine = (landscape: boolean) => setLine(() => <>
      {landscape ? t("foto na horizontal: a endireitar · ") : ""}{withItems ? t("a ler campos e artigos com") : t("a ler com")} <b>{served?.name ?? t("o modelo")}</b> · <Elapsed started={started} />
    </>);
    readingLine(false);
    // Decoded once: the upload (smaller, if the photo is large), the orientation,
    // the thumbnail, the upright view and the photo kept all come from it.
    const opened = await openPhoto(file);
    if (opened?.landscape) readingLine(true);
    let keeping = false;
    try {
      const result = await api.extract(opened?.upload ?? file, withItems);
      const rotation = result.rotation;
      const [thumb, upright] = await Promise.all([
        opened ? opened.thumb(rotation) : Promise.resolve(""),
        opened && rotation ? opened.uprightUrl(rotation) : Promise.resolve(null),
      ]);
      const reading: Reading = { id: `${Date.now()}`, when: new Date().toISOString(), name, thumb, ...result };
      if (upright) showPhoto(upright, <><span>{name}</span><span>{t("endireitada · {turn}", { turn: turnLabel(rotation) })}</span></>);
      setState("done");
      setLine(() => <>
        {t("lido em")} <b>{seconds(result.seconds.total)}</b>
        {rotation === 180 ? t(" · estava de pernas para o ar, endireitei-a") : rotation ? t(" · estava deitada, endireitei-a") : ""}
      </>);
      setAnnounce(t("Lida em {s}.", { s: seconds(result.seconds.total) }));
      print(reading);
      // Saved with its photo as soon as that is ready; edits made meanwhile go with
      // it or after it, never before (the history queues the saves of one reading).
      const kept = opened?.photo(rotation);
      keeping = true;
      void saveNew(reading, kept).finally(() => opened?.close());
    } catch (error) {
      setState("error");
      const message = error instanceof Error ? error.message : "";
      setLine(() => <span className="err">{message || t("Erro ao ler a fatura.")}</span>);
      setAnnounce(message || t("Erro ao ler a fatura."));
      void refresh();
    } finally {
      if (!keeping) opened?.close();
    }
  }, [status, served, withItems, toast, t, showPhoto, print, saveNew, refresh, setLine]);

  // After an error the focus goes to the next photo's button (the inputs it was on
  // went away while it read), unless it is somewhere already.
  useEffect(() => {
    if (state !== "error") return;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    document.getElementById(touch ? "nextCamera" : "nextInput")?.focus({ preventScroll: true });
  }, [state, touch]);

  // A photo dropped on another view comes here to be read.
  const tookHandover = useRef(false);
  useEffect(() => {
    if (tookHandover.current) return;
    tookHandover.current = true;
    const file = takeHandedOver();
    if (file) void readFile(file);
  }, [readFile]);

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

  // The next invoice: straight to the file picker (the camera on a phone, with the
  // gallery as a stub under it), from the finished slip or after an error.
  const showNext = (state === "done" && printed) || state === "error";
  const readNext = (file: File | undefined) => {
    if (!file) return;
    window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
    void readFile(file);
  };
  const next = showNext ? (
    <div className="next">
      <input type="file" id="nextInput" className="visually-hidden" accept="image/*"
        aria-label={t("Ler outra fatura: escolher a foto")}
        onChange={(event) => { readNext(event.target.files?.[0]); event.target.value = ""; }} />
      <input type="file" id="nextCamera" className="visually-hidden" accept="image/*" capture="environment"
        aria-label={t("Ler outra fatura: fotografar")} tabIndex={touch ? 0 : -1}
        onChange={(event) => { readNext(event.target.files?.[0]); event.target.value = ""; }} />
      <label className="next-button" htmlFor={touch ? "nextCamera" : "nextInput"} title={t("Também podes largar a foto em qualquer lado, ou colar com Ctrl+V")}>
        <span className="next-stub"><CameraIcon /></span>
        <span className="next-text">
          <small>{state === "error" ? t("não deu · outra vez") : t("próxima")}</small>
          <span className="only-mouse">{state === "error" ? t("tentar outra foto") : t("ler outra fatura")}</span>
          <span className="only-touch">{state === "error" ? t("tirar outra foto") : t("fotografar outra")}</span>
        </span>
      </label>
      {(touch || (current && state === "done") || (state === "error" && lastFile.current)) && (
        <div className="next-tools">
          {state === "error" && lastFile.current && (
            <button type="button" onClick={() => readNext(lastFile.current ?? undefined)}>{t("tentar de novo")}</button>
          )}
          {touch && <label htmlFor="nextInput">{t("da galeria")}</label>}
          {current && state === "done" && <>
            <button type="button" onClick={() => void copyJson(current).then(() => toast(t("JSON copiado")))}>{t("copiar json")}</button>
            <button type="button" onClick={() => downloadCsv(current)}>{t("descarregar csv")}</button>
          </>}
        </div>
      )}
    </div>
  ) : null;

  return (
    <>
      <main className="desk">
        <p className="visually-hidden" role="status">{announce}</p>
        <section className="stage">
          <PaperTable active={state === "empty"} />
          <DropZone onFile={(file) => void readFile(file)} />
          {photo && state !== "empty" && <Photo src={photo.src} caption={photo.caption} state={state} action={next} />}
        </section>
        <aside className="out">
          <p className="status">{line?.()}</p>
          <Printer />
          <div className="feed">
            {current && (
              <Slip key={current.id} reading={current} printKey={printKey} onEdit={edit}
                onPrinted={() => setPrinted(true)} focusWhenPrinted />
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
