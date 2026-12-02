// The thermal printer the result comes out of (drawn in app.css; its light
// follows body[data-state] and body.printing).
export function Printer() {
  return (
    <div className="printer" aria-hidden="true">
      <div className="printer-top" />
      <div className="printer-front">
        <span className="printer-led" />
        <span className="printer-name">talão</span>
        <span className="printer-grille"><i /><i /><i /><i /><i /></span>
        <span className="printer-slot" />
      </div>
    </div>
  );
}
