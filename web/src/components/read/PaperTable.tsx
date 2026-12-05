// Sample receipts scattered on the empty page: dealt onto the table, drifting
// with the pointer, and pushed aside when a photo is dragged in. They can be
// picked up, thrown and crumpled (paperPhysics.ts).
import { useLayoutEffect, useRef, type CSSProperties } from "react";
import { prefersReducedMotion } from "../../lib/format";
import { useT } from "../../lib/i18n";
import { startTablePhysics, type ScrapSpec } from "./paperPhysics";

interface Scrap extends ScrapSpec {
  shop: string; meta: string; lines: [string, string][]; total: string;
  d: number; w: string; o: number; push: [string, string]; stamp?: boolean; desktopOnly?: boolean;
}

// Made-up Portuguese shops (their receipts stay in Portuguese); every total is the sum of its lines.
const SCRAPS: Scrap[] = [
  { shop: "padaria do largo", meta: "fatura simplificada", lines: [["pão de forma", "1,85"], ["croissant ×2", "2,40"], ["galão", "1,10"]], total: "5,35",
    x: "-1%", y: "9%", r: "6deg", d: 0.8, w: "188px", o: 0.6, push: ["-50px", "-30px"] },
  { shop: "mercearia rosa", meta: "fatura · 2026", lines: [["maçãs", "2,13"], ["leite meio-gordo", "0,89"], ["arroz agulha", "1,29"], ["ovos (12)", "2,79"]], total: "7,10",
    x: "4%", y: "60%", r: "-9deg", d: 0.55, w: "200px", o: 0.55, push: ["-60px", "40px"], stamp: true, desktopOnly: true },
  { shop: "café central", meta: "talão", lines: [["bica", "0,80"], ["pastel de nata", "1,20"], ["água 0,5", "0,90"]], total: "2,90",
    x: "79%", y: "11%", r: "9deg", d: 0.95, w: "176px", o: 0.62, push: ["60px", "-40px"] },
  { shop: "farmácia avenida", meta: "fatura-recibo", lines: [["paracetamol", "2,45"], ["protetor solar", "12,90"]], total: "15,35",
    x: "86%", y: "50%", r: "-7deg", d: 0.5, w: "184px", o: 0.5, push: ["70px", "20px"], desktopOnly: true },
  { shop: "livraria do bairro", meta: "fatura simplificada", lines: [["caderno A5", "3,50"], ["lápis HB ×3", "1,80"]], total: "5,30",
    x: "33%", y: "79%", r: "5deg", d: 0.35, w: "182px", o: 0.5, push: ["-20px", "70px"], desktopOnly: true },
  { shop: "bomba da estrada", meta: "fatura", lines: [["gasóleo 21,6 l", "32,40"]], total: "32,40",
    x: "56%", y: "86%", r: "11deg", d: 0.3, w: "176px", o: 0.45, push: ["40px", "70px"] },
];

const vars = (values: Record<string, string | number>) => values as CSSProperties;

export function PaperTable({ active }: { active: boolean }) {
  const table = useRef<HTMLDivElement>(null);
  const t = useT();
  const activeRef = useRef(active);
  activeRef.current = active;

  // Before the first paint: until the receipts are placed they all sit at the
  // top-left corner, and the deal animation must not run (nor show) from there.
  useLayoutEffect(() => {
    const element = table.current;
    if (!element) return;
    const still = prefersReducedMotion();
    const stop = startTablePhysics(element, SCRAPS, () => activeRef.current, still);
    element.classList.add("placed");
    if (still || !window.matchMedia?.("(pointer: fine)").matches) return stop;
    // The receipts drift with the pointer, the nearer ones (larger --d) more.
    let frame = 0;
    const drift = (event: PointerEvent) => {
      if (frame || !activeRef.current) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        element.style.setProperty("--mx", ((event.clientX / window.innerWidth) * 2 - 1).toFixed(3));
        element.style.setProperty("--my", ((event.clientY / window.innerHeight) * 2 - 1).toFixed(3));
      });
    };
    window.addEventListener("pointermove", drift, { passive: true });
    return () => {
      stop();
      window.removeEventListener("pointermove", drift);
      cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div className="table" ref={table} aria-hidden="true">
      {SCRAPS.map((s, i) => (
        <div key={s.shop} className={`scrap${s.desktopOnly ? " desktop-only" : ""}`} data-index={i}
          style={vars({ "--d": s.d, "--push-x": s.push[0], "--push-y": s.push[1] })}>
          <div className="scrap-float">
            <div className="scrap-paper" style={vars({
              "--w": s.w, "--o": s.o, "--delay": `${(0.15 + i * 0.11).toFixed(2)}s`, "--from-x": i % 2 ? "40px" : "-40px",
            })}>
              <span className="scrap-shop">{s.shop}</span>
              <span className="scrap-meta">{s.meta}</span>
              {s.lines.map(([item, value]) => (
                <span className="scrap-line" key={item}><span>{item}</span><i /><span>{value}</span></span>
              ))}
              <span className="scrap-total"><span>total</span><b>{s.total} €</b></span>
              {s.stamp && <span className="scrap-stamp">{t("confere")}</span>}
              <span className="scrap-creases" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
