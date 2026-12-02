// The latest readings, under the reading page; the whole history is a view of its own.
import { Link } from "react-router-dom";
import { useArchive } from "../../context/Archive";
import { dayLabel } from "../../lib/format";
import type { Reading } from "../../lib/types";
import { CategoryIcon } from "../icons";

export function ReadingCard({ entry, onOpen, disabled }: { entry: Reading; onOpen: (r: Reading) => void; disabled?: boolean }) {
  return (
    <button type="button" title={entry.name} disabled={disabled} onClick={() => onOpen(entry)}>
      <img src={entry.thumb || undefined} alt="" />
      {entry.receipt_category && (
        <span className="a-cat" title={entry.receipt_category}><CategoryIcon name={entry.receipt_category} /></span>
      )}
      <span className="a-company">{entry.fields.company || "sem emitente"}</span>
      <span className="a-meta"><span>{entry.fields.date ? dayLabel(entry.fields.date) : "—"}</span><b>{entry.fields.total || "—"} €</b></span>
    </button>
  );
}

export function Archive({ onOpen, disabled }: { onOpen: (reading: Reading) => void; disabled: boolean }) {
  const { recent, total } = useArchive();
  if (!recent.length) return null;
  return (
    <section className="archive">
      <header>
        <h2>histórico</h2>
        <Link to="/historico">ver as {total} faturas →</Link>
      </header>
      <ol>
        {recent.map((entry) => (
          <li key={entry.id}><ReadingCard entry={entry} onOpen={onOpen} disabled={disabled} /></li>
        ))}
      </ol>
    </section>
  );
}
