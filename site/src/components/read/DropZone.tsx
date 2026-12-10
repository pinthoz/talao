// The empty page: a few words on the left, the blank slip to drop a photo on.
// On a phone the slip opens the camera; two stubs on it pick the camera or the gallery.
import type { ChangeEvent, CSSProperties } from "react";
import { useT } from "../../lib/i18n";
import { useTouch } from "../../lib/pointer";
import { CameraIcon, GalleryIcon, UploadIcon } from "../icons";

const LINES = [88, 62, 76, 48, 82, 56, 70, 40, 66, 78];

export function DropZone({ onFile }: { onFile: (file: File | undefined) => void }) {
  const t = useT();
  const touch = useTouch();
  const pick = (event: ChangeEvent<HTMLInputElement>) => { onFile(event.target.files?.[0]); event.target.value = ""; };
  return (
    <div className="drop">
      <div className="intro">
        <h1>{t("Faturas e talões,")}<br /><em>{t("lidos por ti.")}</em></h1>
        <p>{t("Uma foto chega: a app devolve a empresa, o NIF, a data, o número, o total, o IVA e os artigos com categoria. Corriges o que quiseres e levas tudo em JSON ou CSV.")}</p>
        <p className="drop-meta">{t("lido no teu computador · guardado na tua conta")}</p>
      </div>
      {/* image/*, not a list of types: with a list, Android offers only the files, not the camera */}
      <input type="file" id="fileInput" className="visually-hidden" accept="image/*"
        aria-label={t("Escolher a foto de uma fatura")} onChange={pick} />
      <input type="file" id="cameraInput" className="visually-hidden" accept="image/*" capture="environment"
        aria-label={t("Fotografar uma fatura")} tabIndex={touch ? 0 : -1} onChange={pick} />
      <div className="blank">
        {/* the whole slip picks the photo (see .blank-main::after); the two stubs sit above it */}
        <label className="blank-main" htmlFor={touch ? "cameraInput" : "fileInput"}>
          <UploadIcon />
          <span className="blank-title"><span className="only-mouse">{t("Larga a fatura aqui")}</span><span className="only-touch">{t("Fotografa a fatura")}</span></span>
          <span className="blank-hint">
            <span className="only-mouse">{t("ou")} <u>{t("escolhe uma foto")}</u> · {t("cola com Ctrl+V")}</span>
          </span>
        </label>
        <div className="blank-pick">
          <label className="pick pick-camera" htmlFor="cameraInput">
            <span className="pick-stub"><CameraIcon /></span><span className="pick-text">{t("câmara")}</span>
          </label>
          <label className="pick pick-gallery" htmlFor="fileInput">
            <span className="pick-stub"><GalleryIcon /></span><span className="pick-text">{t("galeria")}</span>
          </label>
        </div>
        <span className="blank-lines" aria-hidden="true">
          {LINES.map((width, i) => <i key={i} style={{ "--w": `${width}%` } as CSSProperties} />)}
          <i className="total-line" style={{ "--w": "34%" } as CSSProperties} />
        </span>
        <span className="blank-dot" aria-hidden="true" />
      </div>
    </div>
  );
}
