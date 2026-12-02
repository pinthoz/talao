// The end of the empty page, as the end of a receipt: what the history adds up
// to, the keyboard shortcuts, a "thank you" stamp and a barcode. It prints itself
// (line by line, like the slips) the first time it scrolls into view.
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { useArchive } from "../../context/Archive";
import { useServer } from "../../context/Server";
import * as api from "../../lib/api";
import { dayLabel, euro, prefersReducedMotion } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { Stats } from "../../lib/types";

/** Bar and space widths (1-3 px) from the code's digits: a barcode for the looks. */
function bars(code: string): number[] {
  const widths: number[] = [1, 1, 1, 1]; // the guard bars
  for (const char of code) {
    const digit = Number(char);
    widths.push(1 + (digit % 3), 1 + ((digit + 1) % 2), 1 + ((digit * 7) % 3), 1 + (digit % 2));
  }
  return [...widths, 1, 1, 1];
}

export function ReceiptEnd() {
  const t = useT();
  const { version } = useArchive();
  const { served } = useServer();
  const [stats, setStats] = useState<Stats | null>(null);
  const [printed, setPrinted] = useState<"waiting" | "printing" | "still">(() => (prefersReducedMotion() ? "still" : "waiting"));
  // The footer is watched, not the receipt: while waiting, the receipt is clipped
  // away, and a clipped element never counts as visible.
  const footer = useRef<HTMLElement>(null);

  useEffect(() => {
    let live = true;
    api.getStats().then((result) => { if (live) setStats(result); }).catch(() => { /* the app is down */ });
    return () => { live = false; };
  }, [version]);

  // Print it the first time it comes into view.
  useEffect(() => {
    const element = footer.current;
    if (!element || printed !== "waiting" || !("IntersectionObserver" in window)) {
      if (printed === "waiting" && !("IntersectionObserver" in window)) setPrinted("still");
      return;
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) { setPrinted("printing"); observer.disconnect(); }
    }, { threshold: 0.25 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [printed]);

  const count = stats?.count ?? 0;
  const number = String(count).padStart(6, "0");
  const code = `560${number}${(count * 7 + 3) % 10}`;
  const lines: [string, string][] = [
    [t("faturas"), String(count)],
    [t("gasto registado"), euro(stats?.total ?? 0)],
    [t("iva pago"), euro(stats?.iva ?? 0)],
    [t("desde"), stats?.first_date ? dayLabel(stats.first_date) : "—"],
    [t("modelo"), served?.name ?? "—"],
  ];
  const keys: [string, string][] = [
    ["Ctrl+V", t("colar uma foto")],
    ["L", t("pegar na lupa")],
    ["Esc", t("largar a lupa")],
  ];

  return (
    <footer className="receipt-end" ref={footer}>
      <div className={`receipt ${printed}`}>
        <p className="receipt-mark">talão<span>.</span></p>
        <p className="receipt-meta">{t("talão simplificado")} · {t("nº")} {number}</p>

        <hr className="receipt-perf" />
        <p className="label">{t("histórico")}</p>
        <ul className="receipt-lines">
          {lines.map(([name, value]) => <li key={name}><span>{name}</span><i /><b>{value}</b></li>)}
        </ul>

        <hr className="receipt-perf" />
        <p className="label">{t("atalhos")}</p>
        <ul className="receipt-lines">
          {keys.map(([key, what]) => <li key={key}><kbd>{key}</kbd><i /><span>{what}</span></li>)}
        </ul>

        <hr className="receipt-perf" />
        <div className="receipt-thanks">
          <span className="receipt-stamp">{t("obrigado")}</span>
          <p>{t("volte sempre")}</p>
        </div>
        <div className="barcode" aria-hidden="true">
          {bars(code).map((width, index) => (
            <i key={index} style={{ "--bar": `${width}px` } as CSSProperties} className={index % 2 ? "space" : ""} />
          ))}
        </div>
        <p className="barcode-digits">{code.slice(0, 1)} {code.slice(1, 7)} {code.slice(7)}</p>
      </div>
    </footer>
  );
}
