// The printed receipt: the fields (editable in place), the items with their
// categories, the total and the stamp. Each new printKey prints it again: it
// comes out of the printer line by line (the longer the receipt, the longer it
// prints), is torn off the roll, and the stamp lands on it.
import { createElement, useLayoutEffect, useRef, type ClipboardEvent, type FormEvent, type KeyboardEvent } from "react";
import { FIELD_LABELS, nifValid, prefersReducedMotion, seconds, turnLabel } from "../../lib/format";
import { locale, useT } from "../../lib/i18n";
import { sound } from "../../lib/sound";
import type { FieldKey, Reading } from "../../lib/types";
import { CategoryIcon } from "../icons";

interface EditableProps {
  field: FieldKey;
  value: string;
  onEdit: (field: FieldKey, value: string) => void;
  as?: "span" | "h2";
  className?: string;
}

/** contentEditable text: set once, then left to the browser (no caret jumps). */
function Editable({ field, value, onEdit, as = "span", className }: EditableProps) {
  const ref = useRef<HTMLElement>(null);
  const t = useT();
  useLayoutEffect(() => {
    if (ref.current) ref.current.textContent = value;
    // only on mount: afterwards the text is the user's
  }, []);
  return createElement(as, {
    ref, className, "data-field": field, contentEditable: true, suppressContentEditableWarning: true, spellCheck: false,
    role: "textbox", "aria-multiline": false, "aria-label": t(FIELD_LABELS[field]),
    onInput: (event: FormEvent<HTMLElement>) => onEdit(field, event.currentTarget.textContent?.trim() ?? ""),
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
    },
    onPaste: (event: ClipboardEvent<HTMLElement>) => { // keep edits plain text
      event.preventDefault();
      document.execCommand("insertText", false, event.clipboardData.getData("text/plain").replace(/\s+/g, " "));
    },
  });
}

function NifCheck({ value }: { value: string }) {
  const t = useT();
  if (!value) return null;
  return nifValid(value)
    ? <span className="check ok">{t("✓ válido")}</span>
    : <span className="check bad">{t("✕ inválido")}</span>;
}

interface SlipProps {
  reading: Reading;
  printKey: number;
  onEdit: (field: FieldKey, value: string) => void;
  onPrinted: () => void;
}

export function Slip({ reading, printKey, onEdit, onPrinted }: SlipProps) {
  const slip = useRef<HTMLElement>(null);
  const t = useT();
  const printed = useRef(onPrinted);
  printed.current = onPrinted;

  useLayoutEffect(() => {
    const element = slip.current;
    if (!element) return;
    element.classList.remove("printing", "torn");
    const height = element.offsetHeight;
    const ms = prefersReducedMotion() ? 0 : Math.round(Math.min(3800, Math.max(1100, height * 2.3)));
    const steps = Math.max(12, Math.round(height / 8)); // about a line of thermal paper every 8 px
    element.style.setProperty("--print-ms", `${ms}ms`);
    element.style.setProperty("--print-steps", String(steps));
    // The stamp is there from the start, so its delay counts from now.
    element.style.setProperty("--stamp-delay", `${ms + 550}ms`);
    void element.offsetWidth; // restart the animation
    element.classList.add("printing");
    document.body.classList.add("printing");
    if (ms) sound.print(ms, steps);
    const stamped = Boolean(element.querySelector(".stamp.on"));
    let stampTimer = 0;
    const tearTimer = window.setTimeout(() => {
      document.body.classList.remove("printing");
      element.classList.remove("printing");
      element.classList.add("torn");
      printed.current();
      if (ms) sound.tear();
      // The stamp lands at about 60% of its 0.32 s animation.
      if (ms && stamped) stampTimer = window.setTimeout(() => sound.stamp(), 550 + 190);
    }, ms);
    return () => {
      window.clearTimeout(tearTimer);
      window.clearTimeout(stampTimer);
      document.body.classList.remove("printing");
    };
  }, [printKey]);

  const f = reading.fields;
  const items = reading.items;
  const check = reading.items_check;
  const meta = [
    reading.model.name,
    seconds(reading.seconds.total),
    reading.rotation ? t("endireitada {turn}", { turn: turnLabel(reading.rotation) }) : "",
    new Date(reading.when).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }),
  ].filter(Boolean);

  return (
    <article className="slip" ref={slip}>
      <p className="label">{t(FIELD_LABELS.company)}</p>
      <Editable as="h2" className="company" field="company" value={f.company} onEdit={onEdit} />
      <dl className="facts">
        <div><dt>{t(FIELD_LABELS.nif_seller)}</dt><dd><Editable field="nif_seller" value={f.nif_seller} onEdit={onEdit} /><NifCheck value={f.nif_seller} /></dd></div>
        <div><dt>{t(FIELD_LABELS.date)}</dt><dd><Editable field="date" value={f.date} onEdit={onEdit} /></dd></div>
        <div><dt>{t(FIELD_LABELS.invoice_number)}</dt><dd><Editable field="invoice_number" value={f.invoice_number} onEdit={onEdit} /></dd></div>
        <div><dt>{t(FIELD_LABELS.nif_buyer)}</dt><dd><Editable field="nif_buyer" value={f.nif_buyer} onEdit={onEdit} /><NifCheck value={f.nif_buyer} /></dd></div>
        <div className="wide"><dt>{t(FIELD_LABELS.address)}</dt><dd><Editable field="address" value={f.address} onEdit={onEdit} /></dd></div>
      </dl>
      {items && (
        <>
          <hr className="perf" />
          <div className="items-head">
            <p className="label">{t("artigos · {n}", { n: items.length })}</p>
            {reading.receipt_category && (
              <span className="cat"><CategoryIcon name={reading.receipt_category} />{t(reading.receipt_category)}</span>
            )}
          </div>
          {items.length ? (
            <ol className="items">
              {items.map((item, index) => {
                // Only what the line does not already say: a quantity not printed at
                // its start, and a category other than the receipt's.
                const quantity = item.quantity && !["1", "1,000", "1.000"].includes(item.quantity)
                  && !item.description.startsWith(`${item.quantity} `) ? `${item.quantity} ×` : "";
                const category = item.category && item.category !== reading.receipt_category ? t(item.category) : "";
                const sub = [quantity, category].filter(Boolean).join(" · ");
                return (
                  <li key={index}>
                    <span className="icon" title={item.category ? t(item.category) : undefined}>{item.category && <CategoryIcon name={item.category} />}</span>
                    <span className="desc">{item.description}</span><span className="lead" />
                    <span className="amt">{item.amount || "—"}</span>
                    {sub && <span className="sub">{sub}</span>}
                  </li>
                );
              })}
            </ol>
          ) : <p className="items-empty">{t("Não encontrei linhas de artigos.")}</p>}
        </>
      )}
      <hr className="perf" />
      <div className="sum">
        <p className="label">{t("total")}</p>
        <p className="total"><Editable field="total" value={f.total} onEdit={onEdit} /><span className="eur">€</span></p>
        <p className="vat"><span className="label">{t("iva")}</span><Editable field="iva_amount" value={f.iva_amount} onEdit={onEdit} /></p>
        {check?.matches_total === true && (
          <div className="stamp on" title={t("A soma dos artigos é igual ao total")}>{t("confere")}</div>
        )}
        {check?.matches_total === false && (
          <div className="stamp on miss" title={t("A soma dos artigos não é igual ao total (descontos ou uma linha mal lida)")}>
            {t("não bate")}<small>{t("soma {sum}", { sum: check.items_sum })}</small>
          </div>
        )}
      </div>
      <p className="meta">{meta.map((part) => <span key={part}>{part}</span>)}</p>
    </article>
  );
}

