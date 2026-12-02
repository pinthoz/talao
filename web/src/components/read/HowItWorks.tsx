// Under the empty reading page: how a reading goes, as one receipt torn in three,
// and under it this month's spending on a long slip of its own. After a reading, the page shows
// the latest readings here instead (Archive).
import { useEffect, useState, type CSSProperties } from "react";
import { useArchive } from "../../context/Archive";
import * as api from "../../lib/api";
import { euro, isoDay } from "../../lib/format";
import { locale, useT } from "../../lib/i18n";
import { Link } from "react-router-dom";
import type { Stats } from "../../lib/types";
import { CategoryIcon } from "../icons";

const STEPS = [
  ["Uma foto", "Fotografa a fatura, larga-a aqui ou cola-a com Ctrl+V. Pode estar torta ou deitada: a talão endireita-a."],
  ["Lida pelo modelo", "Emitente, NIF, data, número, total, IVA e cada artigo com a sua categoria, em 5 a 25 segundos."],
  ["Impressa num talão", "Corriges o que quiseres no próprio talão. Fica no histórico e conta nas despesas."],
] as const;

export function HowItWorks() {
  const t = useT();
  const { version } = useArchive();
  const [month, setMonth] = useState<Stats | null>(null);
  const monthName = new Date().toLocaleDateString(locale(), { month: "long" });

  useEffect(() => {
    let live = true;
    const today = new Date();
    const from = isoDay(new Date(today.getFullYear(), today.getMonth(), 1));
    const to = isoDay(new Date(today.getFullYear(), today.getMonth() + 1, 0));
    api.getStats(from, to).then((stats) => { if (live) setMonth(stats); }).catch(() => { /* the app is down */ });
    return () => { live = false; };
  }, [version]);

  return (
    <section className="how">
      <header><h2>{t("como funciona")}</h2></header>
      <ol className="how-steps">
          {STEPS.map(([title, text], index) => (
            <li key={title}>
              <span className="how-n" aria-hidden="true">{index + 1}</span>
              <b>{t(title)}</b>
              <p>{t(text)}</p>
            </li>
          ))}
      </ol>

      <aside className="month-slip" aria-label={t("este mês")}>
        <div className="month-sum">
          <p className="label">{t("este mês")} · {monthName}</p>
          <p className="month-total">{month ? euro(month.total) : "…"}</p>
          <p className="month-sub">
            {!month ? "" : month.count > 0
              ? <>{t(month.count === 1 ? "{n} fatura" : "{n} faturas", { n: month.count })} · {t("iva")} {euro(month.iva)}</>
              : t("Ainda sem faturas este mês.")}
          </p>
        </div>
        {month && month.by_category.length > 0 && (
          <div className="month-cats">
            <p className="label">{t("por categoria")}</p>
            <ol>
              {month.by_category.slice(0, 3).map((row) => (
                <li key={row.category}>
                  <CategoryIcon name={row.category} />
                  <span>{t(row.category)}</span>
                  <i aria-hidden="true" style={{ "--share": `${month.total ? Math.max(3, (row.total / month.total) * 100) : 0}%` } as CSSProperties} />
                  <b>{euro(row.total)}</b>
                </li>
              ))}
            </ol>
          </div>
        )}
        <Link className="statement" to="/despesas">
          <small>{t("extrato")} · {monthName}</small>
          <span>{t("ver despesas")} <i aria-hidden="true">→</i></span>
        </Link>
      </aside>
    </section>
  );
}
