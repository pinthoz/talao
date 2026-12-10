// Hand-drawn line icons, one per category in src/invoice_items.py. The paths are
// constants of this file (never user data), so inserting them as HTML is safe.

const CATEGORY_PATHS: Record<string, string> = {
  "alimentação": '<path d="M12 7.2c-1.5-1.2-3.2-1.5-4.6-.8C5 7.5 4.5 10.8 5.6 14c1.2 3.6 3.4 6 5.1 6 .6 0 .9-.3 1.3-.3s.7.3 1.3.3c1.7 0 3.9-2.4 5.1-6 1.1-3.2.6-6.5-1.8-7.6-1.4-.7-3.1-.4-4.6.8z"/><path d="M12 7.2c0-2.1 1-3.6 3.2-4.2"/>',
  "restauração": '<path d="M7 3v18M4.5 3v5a2.5 2.5 0 0 0 5 0V3"/><path d="M17.5 21V3c-2.2 1.4-3.5 4-3.5 7.5V13h3.5"/>',
  "transportes": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 10.5h14M8 17v3.5M16 17v3.5"/><circle class="dot" cx="8.5" cy="13.8" r="1"/><circle class="dot" cx="15.5" cy="13.8" r="1"/>',
  "saúde": '<path d="M9.5 3.5h5v6h6v5h-6v6h-5v-6h-6v-5h6z"/>',
  "higiene e beleza": '<path d="M8.5 10h7l1 3v6a2 2 0 0 1-2 2h-5a2 2 0 0 1-2-2v-6z"/><path d="M12 10V6M10 6h5.5M15.5 6v1.5"/>',
  "casa": '<path d="M3.5 11 12 4l8.5 7"/><path d="M6 9.4V20h12V9.4"/><path d="M10 20v-5.5h4V20"/>',
  "animais": '<circle cx="6.5" cy="10.5" r="1.8"/><circle cx="10" cy="6.5" r="1.8"/><circle cx="14.5" cy="6.5" r="1.8"/><circle cx="18" cy="10.5" r="1.8"/><path d="M12.2 12c-2.6 0-5.2 3.6-5.2 5.7 0 1.6 1.4 2.6 2.9 2.3 1-.2 1.5-.6 2.3-.6s1.3.4 2.3.6c1.5.3 2.9-.7 2.9-2.3 0-2.1-2.6-5.7-5.2-5.7z"/>',
  "eletrónica": '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  "vestuário": '<path d="M8.3 4 4 6.8l2 4.4 2.2-1V20h7.6v-9.8l2.2 1 2-4.4L15.7 4c-.6 1.5-2 2.5-3.7 2.5S8.9 5.5 8.3 4z"/>',
  "lazer": '<path d="M3.5 8.5a2.5 2.5 0 0 0 2.5-2.5h12a2.5 2.5 0 0 0 2.5 2.5v1.8a2 2 0 0 0 0 3.4v1.8a2.5 2.5 0 0 0-2.5 2.5H6a2.5 2.5 0 0 0-2.5-2.5v-1.8a2 2 0 0 0 0-3.4z"/><path d="M14.5 7v1.6M14.5 11.2v1.6M14.5 15.4V17"/>',
  "serviços": '<path d="M14.8 3.6a4.6 4.6 0 0 0-5.6 5.9l-5.6 5.6 3.3 3.3 5.6-5.6a4.6 4.6 0 0 0 5.9-5.6L15.6 10l-2.8-.8-.8-2.8z"/>',
  "compras gerais": '<path d="M5 8h14l-1.2 12.5H6.2z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/>',
};

export const CATEGORIES = Object.keys(CATEGORY_PATHS);

export function CategoryIcon({ name }: { name: string }) {
  return (
    <svg className="cat-icon" viewBox="0 0 24 24" aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: CATEGORY_PATHS[name] ?? CATEGORY_PATHS["compras gerais"] }} />
  );
}

export function SoundIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true">
      <path d="M3 8h3l4-3.5v11L6 12H3z" />
      <path className="wave" d="M13 7.2a4 4 0 0 1 0 5.6M15.4 5a7 7 0 0 1 0 10" />
      <path className="cross" d="M13.5 7.5l5 5m0-5-5 5" />
    </svg>
  );
}

export function LoupeIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="M15 15l6 6" /></svg>
  );
}

export function CameraIcon() {
  return (
    <svg className="camera-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M3.5 8.5h3.2l1.6-2.5h7.4l1.6 2.5h3.2v10.5h-17z" /><circle cx="12" cy="13.5" r="3.4" />
    </svg>
  );
}

export function GalleryIcon() {
  return (
    <svg className="gallery-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M4 5.5h16v13H4z" /><path d="m4 16 4.5-4.5 4 4 2.5-2.5 5 5" /><circle cx="15.5" cy="9.5" r="1.5" />
    </svg>
  );
}

// The ticket buttons (Ticket.tsx): one stroke icon each, in the stub's round stamp.
const TICKET_PATHS = {
  download: '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5"/><path d="M5 19.5h14"/>',
  lines: '<path d="M8.5 7h10M8.5 12h10M8.5 17h10"/><circle class="dot" cx="5" cy="7" r="1"/><circle class="dot" cx="5" cy="12" r="1"/><circle class="dot" cx="5" cy="17" r="1"/>',
  history: '<path d="M5 12h13M13 7l5 5-5 5"/>',
  pause: '<path d="M9 6v12M15 6v12"/>',
  play: '<path d="M8 5.5v13l10-6.5z"/>',
  clear: '<path d="M5 7h14M10 7V4.5h4V7M7 7l1 12.5h8L17 7"/>',
  more: '<path d="M6.5 9.5 12 15l5.5-5.5"/>',
  close: '<path d="M7 7l10 10M17 7 7 17"/>',
  json: '<path d="M9 4.5c-2 0-2.5 1-2.5 2.5v2.5c0 1.2-.8 2.5-2 2.5 1.2 0 2 1.3 2 2.5V17c0 1.5.5 2.5 2.5 2.5M15 4.5c2 0 2.5 1 2.5 2.5v2.5c0 1.2.8 2.5 2 2.5-1.2 0-2 1.3-2 2.5V17c0 1.5-.5 2.5-2.5 2.5"/>',
  book: '<path d="M4.5 5.5c2.8-.8 5.3-.5 7.5 1v13c-2.2-1.5-4.7-1.8-7.5-1zM19.5 5.5c-2.8-.8-5.3-.5-7.5 1v13c2.2-1.5 4.7-1.8 7.5-1z"/>',
  code: '<path d="M8.5 7.5 4 12l4.5 4.5M15.5 7.5 20 12l-4.5 4.5M13.5 5l-3 14"/>',
  swap: '<path d="M5 9h13l-3.5-3.5M19 15H6l3.5 3.5"/>',
  logout: '<path d="M10 5H5.5v14H10"/><path d="M10 12h10M16.5 8.5 20 12l-3.5 3.5"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 19.5c.8-3.4 3.6-5.5 7-5.5s6.2 2.1 7 5.5"/>',
  check: '<path d="M6 12.5 10.2 16.5 18 8"/>',
  all: '<rect x="4.5" y="4.5" width="6" height="6" rx="1"/><rect x="13.5" y="4.5" width="6" height="6" rx="1"/><rect x="4.5" y="13.5" width="6" height="6" rx="1"/><rect x="13.5" y="13.5" width="6" height="6" rx="1"/>',
  none: '<circle cx="12" cy="12" r="7.2" stroke-dasharray="3 3"/>',
  sort: '<path d="M8 19V5M4.5 8.5 8 5l3.5 3.5M16 5v14M12.5 15.5 16 19l3.5-3.5"/>',
  back: '<path d="M19 12H6M11 7l-5 5 5 5"/>',
  sound: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
  photos: '<rect x="7.5" y="4.5" width="12" height="12" rx="1.5"/><path d="M4.5 8v11.5H16"/><path d="m9.5 14 3-3.5 2 2.2 1.5-1.4 2 2.7"/>',
};

export type TicketIconName = keyof typeof TICKET_PATHS;

export function TicketIcon({ name }: { name: TicketIconName }) {
  return <svg className="ticket-icon" viewBox="0 0 24 24" aria-hidden="true" dangerouslySetInnerHTML={{ __html: TICKET_PATHS[name] }} />;
}

export function UploadIcon() {
  return (
    <svg className="blank-icon" viewBox="0 0 48 48" aria-hidden="true">
      <path d="M24 31V9M14.5 18.5 24 9l9.5 9.5" /><path d="M9 30v9h30v-9" />
    </svg>
  );
}
