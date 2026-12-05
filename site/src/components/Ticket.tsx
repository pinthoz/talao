// The app's buttons, as small tickets torn off the slip (styles in views.css,
// "tickets"): put TicketFace inside a <button> or link with className "ticket"
// ("ticket hot" for the main one on a page), inside a "ticket-row", which casts
// the shadow (the ticket's notches are a mask, and a mask clips its own shadow).
// Smaller ones, "ticket quiet", hold just a TicketIcon and their text.
import type { ReactNode } from "react";
import { locale, useT } from "../lib/i18n";
import { TicketIcon, type TicketIconName } from "./icons";

export function TicketFace({ icon, kicker, children }: { icon: TicketIconName; kicker?: ReactNode; children: ReactNode }) {
  return (
    <>
      <span className="ticket-stub"><TicketIcon name={icon} /></span>
      <span className="ticket-text">{kicker != null && <small>{kicker}</small>}{children}</span>
    </>
  );
}

// -- tickets that show, not do: the figures next to a page's title ---------------

/** One leaf of a tear-off calendar: month and year on the coloured band, the day big, the weekday. */
function CalendarLeaf({ iso, label }: { iso: string; label: string }) {
  const [year, month, day] = iso.split("-").map(Number);
  const date = new Date(year, month - 1, day);
  const name = (options: Intl.DateTimeFormatOptions) => date.toLocaleDateString(locale(), options).replace(".", "");
  return (
    <span className="cal-leaf">
      <span className="cal-band"><i /><i /><b>{name({ month: "short" })} {year}</b></span>
      <span className="cal-day"><small>{label}</small><b>{day}</b></span>
      <span className="cal-week">{name({ weekday: "long" })}</span>
    </span>
  );
}

/** How long a period is, in the unit that reads best: days, then months, then years. */
function span(from: string, to: string): [number, string, string] {
  const days = Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000) + 1;
  if (days <= 99) return [days, "dia", "dias"];
  if (days <= 730) return [Math.round(days / 30.44), "mês", "meses"];
  return [Math.round(days / 365.25), "ano", "anos"];
}

/** A period as two tear-off calendar leaves, from and to, with its length between them. */
export function PeriodTicket({ from, to }: { from: string; to: string }) {
  const t = useT();
  const [count, one, many] = span(from, to);
  return (
    <div className="ticket-row head-ticket">
      <p className="calendar-range">
        <CalendarLeaf iso={from} label={t("de")} />
        <span className="cal-between"><b>{count}</b><small>{t(count === 1 ? one : many)}</small><i aria-hidden="true" /></span>
        <CalendarLeaf iso={to} label={t("a")} />
      </p>
    </div>
  );
}

/** A count and its total, as the foot of a till receipt. */
export function TotalTicket({ count, label, total }: { count: number; label: string; total: string }) {
  const t = useT();
  return (
    <div className="ticket-row head-ticket">
      <p className="ticket static total-ticket">
        <span className="ticket-stub figure"><b>{count}</b><small>{label}</small></span>
        <span className="ticket-total"><small>{t("total")}</small><b>{total}</b></span>
      </p>
    </div>
  );
}

/** A few steps as a strip of tear-off coupons; label is the whole sentence. */
export function CouponStrip({ label, coupons }: {
  label: string; coupons: { icon?: TicketIconName; mark?: string; title: string; hint: string }[];
}) {
  return (
    <div className="ticket-row head-ticket">
      <p className="ticket static coupon-strip">
        <span className="visually-hidden">{label}</span>
        {coupons.map((coupon) => (
          <span key={coupon.title} className="coupon" aria-hidden="true">
            {coupon.icon ? <TicketIcon name={coupon.icon} /> : <span className="ticket-icon mark">{coupon.mark}</span>}
            <span><b>{coupon.title}</b><small>{coupon.hint}</small></span>
          </span>
        ))}
      </p>
    </div>
  );
}

/**
 * An on/off setting as a wide ticket: the stub, what it does, and a rubber stamp
 * that reads "ligado" (orange, askew, stamped on) or "desligado" (a faint dashed
 * outline). The checkbox stays for the keyboard and screen readers.
 */
export function TicketToggle({ icon, title, hint, checked, onChange }: {
  icon: TicketIconName; title: ReactNode; hint: ReactNode; checked: boolean; onChange: (checked: boolean) => void;
}) {
  const t = useT();
  return (
    <label className={`ticket toggle${checked ? " on" : ""}`}>
      <input type="checkbox" className="visually-hidden" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      <span className="ticket-stub"><TicketIcon name={icon} /></span>
      <span className="toggle-text"><b>{title}</b><small>{hint}</small></span>
      <span className="toggle-stamp" aria-hidden="true">{checked ? t("ligado") : t("desligado")}</span>
    </label>
  );
}
