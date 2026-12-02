import { lang, locale } from "./i18n";
import type { FieldKey } from "./types";

export const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const MAX_IMAGE_BYTES = 25 * 1024 * 1024;

export const FIELD_LABELS: Record<FieldKey, string> = {
  company: "emitente", nif_seller: "nif", date: "data", invoice_number: "fatura nº",
  nif_buyer: "nif cliente", address: "morada", total: "total", iva_amount: "iva",
};

export const seconds = (value: number) => {
  const text = Number(value).toFixed(1);
  return `${lang() === "pt" ? text.replace(".", ",") : text} s`;
};

/** rotation_ccw as the reader sees it: counter-clockwise ↺, clockwise ↻. */
export const turnLabel = (ccw: number) =>
  ({ 90: "90° ↺", 180: "180°", 270: "90° ↻" } as Record<number, string>)[ccw] ?? `${ccw}°`;

/** Portuguese tax ID checksum (the same rule as src/invoice_nif_fallback.py). */
export function nifValid(value: string): boolean {
  const digits = String(value || "").replace(/\D/g, "");
  if (digits.length !== 9 || new Set(digits).size === 1) return false;
  let sum = 0;
  for (let i = 0; i < 8; i += 1) sum += Number(digits[i]) * (9 - i);
  let check = 11 - (sum % 11);
  if (check >= 10) check = 0;
  return Number(digits[8]) === check;
}

export const prefersReducedMotion = () =>
  window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

const euroFormat = new Intl.NumberFormat("pt-PT", { style: "currency", currency: "EUR" });
/** 1234.5 -> "1234,50 €" (Portuguese format). */
export const euro = (value: number | null | undefined) => (value == null ? "—" : euroFormat.format(value));

/** "2026-11-03" -> "3 nov 2026"; other text as it is. */
export function dayLabel(value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value || "");
  if (!match) return value || "—";
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
    .toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" });
}

/** "2026-11" -> "nov 2026" */
export function monthLabel(value: string, short = false): string {
  const [year, month] = value.split("-").map(Number);
  if (!year || !month) return value;
  const date = new Date(year, month - 1, 1);
  return short
    ? date.toLocaleDateString(locale(), { month: "short" }).replace(".", "")
    : date.toLocaleDateString(locale(), { month: "long", year: "numeric" });
}

/** YYYY-MM-DD for a local date. */
export const isoDay = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
