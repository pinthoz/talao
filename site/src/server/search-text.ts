// What the history search looks in (readings.search_text): only the values a
// person would type (the seller, the tax IDs, the invoice number, the item lines,
// the file name and the category), never JSON key names, in one normal form, so
// "cafe" finds "Café" and "nif" does not find every invoice. The search box's text
// goes through the same normalise() (store.ts). Same as fold() and search_text()
// in app/store.py, so the local app and the site find the same readings.
//
// No imports and no path aliases: scripts/migrate.mts loads this file directly
// with Node to fill the column for readings saved before it existed.

/** What Python's str.split() splits on (JavaScript's \s differs a little: \x1c-\x1f, \x85, \ufeff). */
const SPACE = /[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;

/** Unicode NFKD, without combining marks (accents), lowercase, whitespace runs as one space. */
export function normalise(text: string): string {
  return text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(SPACE, " ").replace(/^ | $/g, "");
}

const text = (value: unknown) => (typeof value === "string" ? value : typeof value === "number" ? String(value) : "");

/** The search text of a reading as stored in readings.data (plus its file name). */
export function searchText(data: unknown): string {
  const reading = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
  const fields = (reading.fields && typeof reading.fields === "object" ? reading.fields : {}) as Record<string, unknown>;
  const items = Array.isArray(reading.items) ? reading.items : [];
  const values = [
    fields.company, fields.nif_seller, fields.nif_buyer, fields.invoice_number,
    ...items.map((item: unknown) => (item && typeof item === "object" ? (item as Record<string, unknown>).description : "")),
    reading.name, reading.receipt_category,
  ].filter(Boolean).map(text).filter(Boolean);
  return normalise(values.join(" "));
}
