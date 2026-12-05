// Beside the history: the first readings of the list on a receipt spike, the metal
// spike a café pushes its receipts onto. It follows the list's filters: with two
// invoices found, two are on it. They drop onto it one by one (also when the
// filters bring others). The first of the list is on top, run through
// by the spike; the older ones are a pile of paper edges until hovered, when
// one comes to the front and shows what it was. Clicking opens it.
import { useLayoutEffect, useRef, type CSSProperties } from "react";
import { dayLabel } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { Reading } from "../../lib/types";
import { Link } from "react-router-dom";

const ON_THE_SPIKE = 9;
const TILTS = [-7, 6, -3, 9, -6, 2, -9, 5, -2];
const WIDTHS = [150, 142, 156, 146, 152, 140, 154, 148, 152];
const HEIGHTS = [98, 108, 94, 112, 100, 106, 96, 110, 104];

export function Spike({ readings, total, filtered, loading }: { readings: Reading[]; total: number; filtered: boolean; loading: boolean }) {
  const t = useT();
  const pinned = readings.slice(0, ON_THE_SPIKE).reverse(); // the first of the list on top
  const top = pinned.length - 1;
  const aside = useRef<HTMLElement>(null);

  // Centred in the screen below the page title ("Histórico"): where the title
  // starts and how tall the spike is are measured, the stylesheet does the rest.
  useLayoutEffect(() => {
    const element = aside.current;
    if (!element) return;
    const measure = () => {
      const title = element.parentElement?.querySelector(".page-head");
      if (title) element.style.setProperty("--from", `${title.getBoundingClientRect().top + window.scrollY}px`);
      element.style.setProperty("--spike-h", `${element.offsetHeight}px`);
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  return (
    <aside className="spike" ref={aside} aria-label={t("as últimas faturas, no espeto")}>
      <div className="spike-stand" style={{ "--top": top } as CSSProperties}>
        <div className="spike-rod" aria-hidden="true" />
        <ol className="spike-slips">
          {pinned.map((reading, index) => (
            <li key={reading.id} className={index === top ? "top" : "under"} style={{
              "--i": index, "--r": `${TILTS[index % TILTS.length]}deg`, "--delay": `${0.2 + index * 0.11}s`,
              "--w": `${WIDTHS[index % WIDTHS.length]}px`, "--h": `${index === top ? 104 : HEIGHTS[index % HEIGHTS.length]}px`,
            } as CSSProperties}>
              <Link to={`/historico/${encodeURIComponent(reading.id)}`} className="spike-slip" title={reading.name}>
                <b>{reading.fields.company || t("sem emitente")}</b>
                <small>{reading.fields.date ? dayLabel(reading.fields.date) : t("sem data")}</small>
                <span className="spike-hole" aria-hidden="true" />
                <span className="spike-total"><span>{t("total")}</span><span>{reading.fields.total ? `${reading.fields.total} €` : "—"}</span></span>
              </Link>
            </li>
          ))}
        </ol>
        {/* the spike again, in front of the top slip down to its hole: it goes through */}
        {pinned.length > 0 && <div className="spike-rod front" aria-hidden="true" />}
        <div className="spike-base" aria-hidden="true" />
      </div>
      <p className="spike-caption">
        {loading ? "" : !pinned.length ? t("o espeto está vazio")
          : filtered ? (pinned.length === 1 && total === 1 ? t("o único resultado, no espeto")
              : t(total > pinned.length ? "os {n} primeiros resultados, no espeto" : "os {n} resultados, no espeto", { n: pinned.length }))
          : t(pinned.length === 1 ? "a última, no espeto" : "as últimas {n}, no espeto", { n: pinned.length })}
      </p>
    </aside>
  );
}
