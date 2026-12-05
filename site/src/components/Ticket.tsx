// The app's buttons, as small tickets torn off the slip (styles in views.css,
// "tickets"): put TicketFace inside a <button> or link with className "ticket"
// ("ticket hot" for the main one on a page), inside a "ticket-row", which casts
// the shadow (the ticket's notches are a mask, and a mask clips its own shadow).
// Smaller ones, "ticket quiet", hold just a TicketIcon and their text.
import type { ReactNode } from "react";
import { useT } from "../lib/i18n";
import { TicketIcon, type TicketIconName } from "./icons";

export function TicketFace({ icon, kicker, children }: { icon: TicketIconName; kicker?: ReactNode; children: ReactNode }) {
  return (
    <>
      <span className="ticket-stub"><TicketIcon name={icon} /></span>
      <span className="ticket-text">{kicker != null && <small>{kicker}</small>}{children}</span>
    </>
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
