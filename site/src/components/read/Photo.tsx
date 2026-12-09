// The photo being read, always whole. While reading, the scanner sweeps it.
// The loupe button (or L) puts a loupe in your hand: the pointer becomes a small
// loupe and, over the photo, a real one magnifies the photo itself (the
// full-resolution file); the wheel changes how much. On a touch screen the glass
// sits above the finger. Without the loupe, a click opens the photo at its own
// size in a viewer that scrolls.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../lib/i18n";
import type { ReadState } from "../../lib/types";
import { LoupeIcon } from "../icons";
import { Scanner } from "./Scanner";

const LENS_SIZE = 210;
const LENS_BORDER = 5;
const TOUCH_LIFT = 130; // px above the finger

interface PhotoProps {
  src: string;
  caption: ReactNode;
  state: ReadState;
  /** Shown over the photo's top-left corner (the next invoice's button). */
  action?: ReactNode;
}

export function Photo({ src, caption, state, action }: PhotoProps) {
  const figure = useRef<HTMLElement>(null);
  const image = useRef<HTMLImageElement>(null);
  const scanner = useRef<HTMLDivElement>(null);
  const lens = useRef<HTMLDivElement>(null);
  const zoom = useRef(3);
  const lastEvent = useRef<{ clientX: number; clientY: number; pointerType: string } | null>(null);
  const [magnifying, setMagnifying] = useState(false);
  const t = useT();
  const [viewer, setViewer] = useState<"off" | "real" | "fit">("off");
  const touch = window.matchMedia?.("(pointer: coarse)").matches ?? false;

  // The scanner covers exactly the photo (centred in its frame); a taller photo
  // takes a little longer per pass. The gun stands to the photo's right when
  // there is room, otherwise just inside its edge.
  const placeScanner = useCallback(() => {
    const img = image.current;
    const fig = figure.current;
    const scan = scanner.current;
    if (!img || !fig || !scan || !img.naturalWidth) return;
    const outer = fig.getBoundingClientRect();
    const box = img.getBoundingClientRect();
    Object.assign(scan.style, {
      left: `${box.left - outer.left}px`, top: `${box.top - outer.top}px`,
      width: `${box.width}px`, height: `${box.height}px`,
    });
    scan.style.setProperty("--scan-ms", `${Math.round(1800 + box.height * 1.6)}ms`);
    const limit = Math.min(window.innerWidth - 8, (document.querySelector(".out")?.getBoundingClientRect().left ?? Infinity) - 8);
    scan.classList.toggle("inset", limit - box.right < 118);
  }, []);

  useLayoutEffect(() => {
    const frame = image.current?.parentElement;
    if (!frame) return;
    const observer = new ResizeObserver(placeScanner);
    observer.observe(frame);
    window.addEventListener("resize", placeScanner);
    return () => { observer.disconnect(); window.removeEventListener("resize", placeScanner); };
  }, [placeScanner]);

  useEffect(() => { if (state === "reading") placeScanner(); }, [state, placeScanner]);

  // The loupe is put down while reading, and its glass follows the photo shown.
  useEffect(() => { if (state !== "done") setMagnifying(false); }, [state]);
  useEffect(() => {
    document.body.classList.toggle("magnifying", magnifying);
    if (!magnifying && lens.current) lens.current.hidden = true;
    return () => document.body.classList.remove("magnifying");
  }, [magnifying]);
  useEffect(() => { if (lens.current) lens.current.style.backgroundImage = `url("${src}")`; }, [src, magnifying]);

  const placeLens = useCallback((event: { clientX: number; clientY: number; pointerType: string }) => {
    const img = image.current;
    const glass = lens.current;
    if (!img || !glass) return;
    const box = img.getBoundingClientRect();
    const lift = event.pointerType === "touch" ? TOUCH_LIFT : 0;
    const x = event.clientX - box.left;
    const y = event.clientY - lift - box.top;
    if (!magnifying || viewer !== "off" || x < 0 || y < 0 || x > box.width || y > box.height) {
      glass.hidden = true;
      return;
    }
    lastEvent.current = event;
    glass.hidden = false;
    glass.style.left = `${event.clientX}px`;
    glass.style.top = `${event.clientY - lift}px`;
    const centre = LENS_SIZE / 2 - LENS_BORDER;
    glass.style.backgroundSize = `${box.width * zoom.current}px ${box.height * zoom.current}px`;
    glass.style.backgroundPosition = `${centre - x * zoom.current}px ${centre - y * zoom.current}px`;
    glass.dataset.zoom = `${String(Math.round(zoom.current * 10) / 10).replace(".", ",")}×`;
  }, [magnifying, viewer]);

  // The wheel needs a non-passive listener to stop the page from scrolling.
  useEffect(() => {
    const img = image.current;
    if (!img) return;
    const wheel = (event: WheelEvent) => {
      if (!magnifying || lens.current?.hidden) return;
      event.preventDefault();
      zoom.current = Math.min(8, Math.max(1.5, zoom.current * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
      placeLens(lastEvent.current ?? { clientX: event.clientX, clientY: event.clientY, pointerType: "mouse" });
    };
    img.addEventListener("wheel", wheel, { passive: false });
    return () => img.removeEventListener("wheel", wheel);
  }, [magnifying, placeLens]);

  // Keys: Esc closes the viewer, then puts the loupe down; L picks it up or puts it down.
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if (event.key === "Escape" && viewer !== "off") { setViewer("off"); return; }
      if (event.key === "Escape" && magnifying) { setMagnifying(false); return; }
      const typing = (event.target as HTMLElement | null)?.closest?.("input, textarea, [contenteditable]");
      if (!typing && !event.ctrlKey && !event.metaKey && !event.altKey && (event.key === "l" || event.key === "L")
          && state !== "reading") setMagnifying((on) => !on);
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, [viewer, magnifying, state]);

  useEffect(() => {
    document.documentElement.style.overflow = viewer === "off" ? "" : "hidden";
    return () => { document.documentElement.style.overflow = ""; };
  }, [viewer]);

  // The viewer keeps the focus inside while open, and gives it back on closing.
  const dialog = useRef<HTMLDivElement>(null);
  const isOpen = viewer !== "off";
  useEffect(() => {
    if (!isOpen) return;
    const before = document.activeElement as HTMLElement | null;
    dialog.current?.querySelector<HTMLButtonElement>("[data-close]")?.focus();
    return () => { if (before?.isConnected) before.focus(); };
  }, [isOpen]);
  const trapFocus = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Tab") return;
    const stops = [...(dialog.current?.querySelectorAll<HTMLElement>("button") ?? [])];
    if (!stops.length) return;
    const first = stops[0];
    const last = stops[stops.length - 1];
    if (event.shiftKey && (document.activeElement === first || !dialog.current?.contains(document.activeElement))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !dialog.current?.contains(document.activeElement))) {
      event.preventDefault();
      first.focus();
    }
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLImageElement>) => {
    if (!magnifying) return;
    if (event.pointerType === "touch") {
      try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* ignore */ }
    }
    placeLens(event);
  };

  const hint = magnifying
    ? (touch ? t("arrasta o dedo na foto · toca na lupa para a largar") : t("roda para mais ou menos zoom · Esc ou L para largar a lupa"))
    : (touch ? t("toca na lupa para ampliar · toca na foto para a ver em grande")
             : t("clica na lupa (ou L) para ampliar · clica na foto para a ver em grande"));

  return (
    <figure className="photo" ref={figure}>
      <div className="photo-frame">
        {/* A click (or Enter / Space) opens the viewer. */}
        <img ref={image} src={src} alt={t("Fatura enviada")} onLoad={placeScanner}
          role="button" tabIndex={0} aria-label={t("Ver a foto da fatura em tamanho grande")} aria-haspopup="dialog"
          onPointerDown={onPointerDown}
          onPointerMove={(event) => { if (event.pointerType !== "touch" || event.buttons) placeLens(event); }}
          onPointerLeave={(event) => { if (event.pointerType !== "touch" && lens.current) lens.current.hidden = true; }}
          onPointerUp={(event) => { if (event.pointerType === "touch" && lens.current) lens.current.hidden = true; }}
          onClick={() => { if (!magnifying) setViewer("real"); }}
          onKeyDown={(event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            setViewer("real");
          }} />
        <button className="loupe-button" type="button" aria-pressed={magnifying}
          title={magnifying ? t("Largar a lupa (L)") : t("Pegar na lupa (L)")}
          onClick={(event) => { event.stopPropagation(); setMagnifying((on) => !on); }}>
          <LoupeIcon />
        </button>
        {action}
      </div>
      <Scanner ref={scanner} />
      <figcaption>{caption}</figcaption>
      <p className="photo-hint">{hint}</p>
      {createPortal(<div className="lens" ref={lens} hidden style={{ ["--lens" as string]: `${LENS_SIZE}px` }} />, document.body)}
      {viewer !== "off" && createPortal(
        <div ref={dialog} className={`viewer${viewer === "fit" ? " fit" : ""}`} role="dialog" aria-modal="true" aria-label={t("Foto da fatura em tamanho grande")}
          onKeyDown={trapFocus}>
          <div className="viewer-bar">
            <button type="button" onClick={() => setViewer(viewer === "fit" ? "real" : "fit")}>
              {viewer === "fit" ? t("tamanho real") : t("ajustar ao ecrã")}
            </button>
            <button type="button" data-close onClick={() => setViewer("off")}>{t("fechar ✕")}</button>
          </div>
          <img src={src} alt={t("Fatura em tamanho grande")} onClick={() => setViewer("off")} />
        </div>,
        document.body,
      )}
    </figure>
  );
}
