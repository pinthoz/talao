// The empty page: a few words on the left, the blank slip to drop a photo on.
import type { CSSProperties } from "react";
import { useT } from "../../lib/i18n";
import { UploadIcon } from "../icons";

const LINES = [88, 62, 76, 48, 82, 56, 70, 40, 66, 78];

export function DropZone({ onFile }: { onFile: (file: File | undefined) => void }) {
  const t = useT();
  return (
    <div className="drop">
      <div className="intro">
        <h1>{t("Faturas e talões,")}<br /><em>{t("lidos por ti.")}</em></h1>
        <p>{t("Uma foto chega: a app devolve a empresa, o NIF, a data, o número, o total, o IVA e os artigos com categoria. Corriges o que quiseres e levas tudo em JSON ou CSV.")}</p>
        <p className="drop-meta">{t("lido no teu computador · guardado na tua conta")}</p>
      </div>
      <input type="file" id="fileInput" className="visually-hidden" accept="image/jpeg,image/png,image/webp"
        aria-label={t("Escolher a foto de uma fatura")}
        onChange={(event) => { onFile(event.target.files?.[0]); event.target.value = ""; }} />
      <label className="blank" htmlFor="fileInput">
        <UploadIcon />
        <span className="blank-title"><span className="only-mouse">{t("Larga a fatura aqui")}</span><span className="only-touch">{t("Fotografa a fatura")}</span></span>
        <span className="blank-hint">
          <span className="only-mouse">{t("ou")} <u>{t("escolhe uma foto")}</u> · {t("cola com Ctrl+V")}</span>
          <span className="only-touch"><u>{t("abrir câmara ou galeria")}</u></span>
        </span>
        <span className="blank-lines" aria-hidden="true">
          {LINES.map((width, i) => <i key={i} style={{ "--w": `${width}%` } as CSSProperties} />)}
          <i className="total-line" style={{ "--w": "34%" } as CSSProperties} />
        </span>
        <span className="blank-dot" aria-hidden="true" />
      </label>
    </div>
  );
}
