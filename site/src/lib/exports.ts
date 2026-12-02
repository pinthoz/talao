import { FIELD_LABELS } from "./format";
import { t } from "./i18n";
import type { FieldKey, Reading } from "./types";

export function exportRecord(record: Reading) {
  return {
    fields: record.fields, items: record.items, receipt_category: record.receipt_category,
    items_check: record.items_check, model: record.model.id, file: record.name, read_at: record.when,
    edited: Boolean(record.edited),
  };
}

export async function copyJson(record: Reading): Promise<void> {
  const text = JSON.stringify(exportRecord(record), null, 2);
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = Object.assign(document.createElement("textarea"), { value: text });
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
}

/** CSV with ";" (Portuguese Excel) and a BOM so the accents survive. */
export function downloadCsv(record: Reading): void {
  const cell = (value: unknown) => {
    const text = String(value ?? "");
    return /[;"\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const rows: unknown[][] = [
    [t("campo"), t("valor")],
    ...(Object.entries(FIELD_LABELS) as [FieldKey, string][]).map(([key, label]) => [t(label), record.fields[key]]),
  ];
  if (record.items) {
    rows.push([], [t("artigo"), t("quantidade"), t("valor"), t("categoria")]);
    record.items.forEach((item) => rows.push([item.description, item.quantity, item.amount, item.category]));
  }
  const csv = "﻿" + rows.map((row) => row.map(cell).join(";")).join("\r\n");
  const link = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" })),
    download: `${(record.fields.company || "fatura").replace(/[^\p{L}\p{N}]+/gu, "-").slice(0, 40)}-${record.fields.date || "sem-data"}.csv`,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
