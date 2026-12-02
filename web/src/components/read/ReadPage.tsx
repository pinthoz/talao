// Reading one invoice: drop, paste or pick a photo; the scanner reads it; the
// printer prints the result; corrections are saved to the archive.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import { useSettings } from "../../context/Settings";
import { useToast } from "../../context/Toasts";
import * as api from "../../lib/api";
import { copyJson, downloadCsv } from "../../lib/exports";
import { ACCEPTED_TYPES, MAX_IMAGE_BYTES, seconds, turnLabel } from "../../lib/format";
import { isLandscape, makePhoto, makeThumb, uprightPhotoUrl } from "../../lib/image";
import { sound } from "../../lib/sound";
import type { ReadState, Reading } from "../../lib/types";
import { useNavigate } from "react-router-dom";
import { useDebouncedEdit } from "./useDebouncedEdit";
import { Archive } from "./Archive";
import { DropZone } from "./DropZone";
import { PaperTable } from "./PaperTable";
import { Photo } from "./Photo";
import { Printer } from "./Printer";
import { Slip } from "./Slip";

interface Shown { src: string; caption: ReactNode }

export function ReadPage() {
  const toast = useToast();
  const { items: withItems } = useSettings();
  const { status, served, setReading, refresh } = useServer();
  const { keep } = useArchive();
  const navigate = useNavigate();

  const [state, setState] = useState<ReadState>("empty");
  const [line, setLine] = useState<ReactNode>(null);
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
    if (stateRef.current === "reading" || status?.switching) { toast("Espera que acabe."); return; }
    if (!ACCEPTED_TYPES.includes(file.type)) { toast("Usa uma foto JPG, PNG ou WebP."); return; }
    if (file.size > MAX_IMAGE_BYTES) { toast("A imagem tem mais de 25 MB."); return; }
    const name = file.name || "imagem colada";
    showPhoto(URL.createObjectURL(file), <><span>{name}</span><span>{Math.round(file.size / 1024)} KB</span></>);
    setCurrent(null);
    setState("reading");
    const started = performance.now();
    // The server turns a landscape photo upright before reading it.
    const landscape = await isLandscape(file);
    const model = served?.name ?? "o modelo";
    const tick = () => setLine(<>
      {landscape ? "foto na horizontal: a endireitar · " : ""}a ler{withItems ? " campos e artigos" : ""} com <b>{model}</b> · {seconds((performance.now() - started) / 1000)}
    </>);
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
        if (upright) showPhoto(upright, <><span>{name}</span><span>endireitada · {turnLabel(result.rotation)}</span></>);
      }
      window.clearInterval(timer);
      setState("done");
      const fixed = result.rotation === 180 ? " · estava de pernas para o ar, endireitei-a"
        : result.rotation ? " · estava deitada, endireitei-a" : "";
      setLine(<>lido em <b>{seconds(result.seconds.total)}</b>{fixed}</>);
      print(reading);
      void makePhoto(file, result.rotation).then((photo) => keep(reading, photo || undefined));
    } catch (error) {
      window.clearInterval(timer);
      setState("error");
      setLine(<span className="err">{error instanceof Error ? error.message : "Erro ao ler a fatura."}</span>);
      void refresh();
    }
  }, [status?.switching, served, withItems, toast, showPhoto, print, keep, refresh]);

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

  const again = () => {
    setCurrent(null);
    setPhoto(null);
    setLine(null);
    setState("empty");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <>
      <main className="desk">
        <section className="stage">
          <PaperTable active={state === "empty"} />
          <DropZone onFile={(file) => void readFile(file)} />
          {photo && state !== "empty" && <Photo src={photo.src} caption={photo.caption} state={state} />}
        </section>
        <aside className="out" aria-live="polite">
          <p className="status">{line}</p>
          <Printer />
          <div className="feed">
            {current && (
              <Slip key={current.id} reading={current} printKey={printKey} onEdit={edit}
                onPrinted={() => setPrinted(true)} />
            )}
          </div>
          {current && printed && (
            <nav className="actions">
              <button type="button" onClick={() => void copyJson(current).then(() => toast("JSON copiado"))}>copiar json</button>
              <button type="button" onClick={() => downloadCsv(current)}>descarregar csv</button>
              <button type="button" onClick={again}>nova fatura</button>
            </nav>
          )}
        </aside>
      </main>
      <Archive onOpen={(entry) => navigate(`/historico/${encodeURIComponent(entry.id)}`)} disabled={state === "reading"} />
    </>
  );
}
