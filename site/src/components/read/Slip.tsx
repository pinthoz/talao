// The printed receipt: the fields (editable in place), the items with their
// categories, the total and the stamp. Each new printKey prints it again: it
// comes out of the printer line by line (the longer the receipt, the longer it
// prints), is torn off the roll, and the stamp lands on it.
import { useLayoutEffect, useRef, type ClipboardEvent, type FormEvent, type KeyboardEvent } from "react";
import { FIELD_LABELS, nifValid, prefersReducedMotion, seconds, turnLabel } from "../../lib/format";
import { locale, useT } from "../../lib/i18n";
import { sound } from "../../lib/sound";
import type { FieldKey, ItemsCheck, Reading } from "../../lib/types";
import { CATEGORIES, CategoryIcon } from "../icons";
import { Select } from "../Select";
import type { SlipEdit } from "./useDebouncedEdit";

interface EditableProps {
  field: FieldKey;
  value: string;
  onEdit: (field: FieldKey, value: string) => void;
  className?: string;
}

/** contentEditable text: the browser's while it has the focus (no caret jumps);
 *  a value changed from outside (the items' sum as the total) is shown otherwise. */
function Editable({ field, value, onEdit, className }: EditableProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const t = useT();
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || element === document.activeElement) return;
    if ((element.textContent ?? "").trim() !== value) element.textContent = value;
  }, [value]);
  return (
    <span ref={ref} className={className} data-field={field} contentEditable suppressContentEditableWarning spellCheck={false}
      role="textbox" aria-multiline={false} aria-label={t(FIELD_LABELS[field])}
      onInput={(event: FormEvent<HTMLElement>) => onEdit(field, event.currentTarget.textContent?.trim() ?? "")}
      onKeyDown={(event: KeyboardEvent<HTMLElement>) => {
        if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
      }}
      onPaste={(event: ClipboardEvent<HTMLElement>) => { // keep edits plain text
        event.preventDefault();
        document.execCommand("insertText", false, event.clipboardData.getData("text/plain").replace(/\s+/g, " "));
      }} />
  );
}

/** "1.234,56", "1,234.56", "12,30 €", "2,00-" -> 1234.56 ...; null when it is no amount
 *  (as src/invoice_amounts.py parse_amount). */
function amountValue(text: string): number | null {
  let s = String(text ?? "").replace(/eur(os?)?|€|[\s  ']/gi, "");
  let negative = false;
  if (s.startsWith("(") && s.endsWith(")")) { negative = true; s = s.slice(1, -1); }
  if (/^[-−–+]/.test(s)) { negative = negative || s[0] !== "+"; s = s.slice(1); } else if (/[-−–]$/.test(s)) { negative = true; s = s.slice(0, -1); }
  s = s.replace(/[.,]$/, "");
  if (!/^\d[\d.,]*$/.test(s)) return null;
  const comma = s.lastIndexOf(",");
  const dot = s.lastIndexOf(".");
  if (comma >= 0 && dot >= 0) s = comma > dot ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
  else if (comma >= 0) s = s.split(",").length > 2 ? s.replace(/,/g, "") : s.replace(",", ".");
  else if (dot >= 0 && s.split(".").length > 2) s = s.replace(/\./g, "");
  const value = Number(s);
  return Number.isFinite(value) ? (negative ? -value : value) : null;
}

/** Does the items' sum match the total as it is now (edited or not)? The server
 *  says so for the total it read; within a cent, as src/invoice_items.py. */
function matchesTotal(check: ItemsCheck, total: string): boolean | null {
  // Lines without an amount: the sum is not the whole receipt (the server says null).
  if (check.missing_amounts || (check.matches_total === null && check.missing_amounts === undefined)) return null;
  const sum = amountValue(check.items_sum);
  const value = amountValue(total);
  if (sum === null || value === null) return null;
  return Math.abs(Math.round(sum * 100) - Math.round(value * 100)) <= 1;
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
  /** useDebouncedEdit: the fields, the category, and how the saves go. */
  onEdit: SlipEdit;
  onPrinted: () => void;
  /** Take the focus once printed (when nothing else has it): a new reading. */
  focusWhenPrinted?: boolean;
}

export function Slip({ reading, printKey, onEdit, onPrinted, focusWhenPrinted = false }: SlipProps) {
  const slip = useRef<HTMLElement>(null);
  const t = useT();
  const printed = useRef(onPrinted);
  printed.current = onPrinted;
  const focusing = useRef(focusWhenPrinted);
  focusing.current = focusWhenPrinted;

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
    let settleTimer = 0;
    const tearTimer = window.setTimeout(() => {
      document.body.classList.remove("printing");
      element.classList.remove("printing");
      element.classList.add("torn");
      printed.current();
      // The inputs went away while it read: the focus comes to the result.
      const active = document.activeElement;
      if (focusing.current && (!active || active === document.body)) element.focus({ preventScroll: true });
      if (ms) sound.tear();
      // The stamp lands at about 60% of its 0.32 s animation.
      if (ms && stamped) stampTimer = window.setTimeout(() => sound.stamp(), 550 + 190);
      // Once it has landed, a stamp that changes (the total edited) lands at once.
      settleTimer = window.setTimeout(() => element.style.setProperty("--stamp-delay", "0ms"), 550 + 400);
    }, ms);
    return () => {
      window.clearTimeout(tearTimer);
      window.clearTimeout(stampTimer);
      window.clearTimeout(settleTimer);
      document.body.classList.remove("printing");
    };
  }, [printKey]);

  const f = reading.fields;
  const items = reading.items;
  const check = reading.items_check;
  const matches = check ? matchesTotal(check, f.total) : null;
  const receiptCategory = reading.receipt_category ?? "";
  // The categories to pick from (and the one it has, when that is none of them).
  const categories = [
    ...(CATEGORIES.includes(receiptCategory) ? []
      : [{ value: receiptCategory, label: receiptCategory ? t(receiptCategory) : t("sem categoria") }]),
    ...CATEGORIES.map((name) => ({ value: name, label: t(name), icon: <CategoryIcon name={name} /> })),
  ];
  const saving = onEdit.saving?.id === reading.id ? onEdit.saving.state : null;
  const meta = [
    reading.model.name,
    seconds(reading.seconds.total),
    reading.rotation ? t("endireitada {turn}", { turn: turnLabel(reading.rotation) }) : "",
    new Date(reading.when).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }),
  ].filter(Boolean);

  return (
    <article className="slip" ref={slip} tabIndex={-1} aria-label={t("talão impresso")}>
      <p className="label">{t(FIELD_LABELS.company)}</p>
      {/* A heading still (named by the text inside), and a field to edit in it. */}
      <h2 className="company"><Editable field="company" value={f.company} onEdit={onEdit} /></h2>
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
            <Select title={t("Categoria")} value={receiptCategory} choices={categories}
              onChange={(value) => { if (value !== receiptCategory) onEdit("receipt_category", value, true); }} />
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
        {check && matches === true && (
          <div className="stamp on" title={t("A soma dos artigos é igual ao total")}>{t("confere")}</div>
        )}
        {check && matches === false && (
          <button type="button" className="stamp on miss" title={t("usar a soma como total")}
            aria-label={t("Não bate: usar a soma, {sum}, como total", { sum: check.items_sum })}
            onClick={() => onEdit("total", check.items_sum, true)}>
            {t("não bate")}<small>{t("soma {sum}", { sum: check.items_sum })}</small>
          </button>
        )}
      </div>
      <p className="meta">
        {meta.map((part) => <span key={part}>{part}</span>)}
        {saving === "saving" && <span className="save-state">{t("a guardar…")}</span>}
        {saving === "saved" && <span className="save-state">{t("guardado")}</span>}
        {saving === "failed" && (
          <button type="button" className="save-state failed" onClick={onEdit.retry}>{t("não guardado · tentar de novo")}</button>
        )}
      </p>
    </article>
  );
}

