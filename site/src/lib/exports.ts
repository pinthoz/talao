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

// CSV with ";" (Portuguese Excel) and a BOM so the accents survive.
const cell = (value: unknown) => {
  const text = String(value ?? "");
  return /[;"\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

function saveCsv(rows: unknown[][], name: string): void {
  const csv = "﻿" + rows.map((row) => row.map(cell).join(";")).join("\r\n");
  const link = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" })),
    download: name,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** One photo of a batch: its file, how it went, and the reading when there is one. */
export interface BatchRow { file: string; state: string; reading?: Reading; error?: string }

/**
 * Every photo given to a batch, in order: the history's columns (one row per
 * photo, or per item line with withItems), then the photo's state and error,
 * so the ones not read yet or that failed are in the file too.
 */
export function downloadBatchCsv(rows: BatchRow[], withItems = false): void {
  const head = [t("data"), t("emitente"), t("nif emitente"), t("nif cliente"), t("fatura nº"), t("total"), t("iva"),
    t("categoria"), t("ficheiro"), t("lido em"), t("estado"), t("erro")];
  const out: unknown[][] = [withItems ? [...head, t("artigo"), t("quantidade"), t("valor"), t("categoria do artigo")] : head];
  for (const row of rows) {
    const reading = row.reading;
    const f = reading?.fields;
    const base = [f?.date, f?.company, f?.nif_seller, f?.nif_buyer, f?.invoice_number, f?.total, f?.iva_amount,
      reading?.receipt_category ? t(reading.receipt_category) : "", row.file, reading?.when, row.state, row.error];
    const items = reading?.items ?? [];
    if (withItems && items.length) items.forEach((item) => out.push([...base, item.description, item.quantity, item.amount, t(item.category || "")]));
    else out.push(withItems ? [...base, "", "", "", ""] : base);
  }
  saveCsv(out, `${t("lote")}-${new Date().toISOString().slice(0, 10)}${withItems ? `-${t("artigos")}` : ""}.csv`);
}

export function downloadCsv(record: Reading): void {
  const rows: unknown[][] = [
    [t("campo"), t("valor")],
    ...(Object.entries(FIELD_LABELS) as [FieldKey, string][]).map(([key, label]) => [t(label), record.fields[key]]),
  ];
  if (record.items) {
    rows.push([], [t("artigo"), t("quantidade"), t("valor"), t("categoria")]);
    record.items.forEach((item) => rows.push([item.description, item.quantity, item.amount, item.category]));
  }
  saveCsv(rows, `${(record.fields.company || "fatura").replace(/[^\p{L}\p{N}]+/gu, "-").slice(0, 40)}-${record.fields.date || "sem-data"}.csv`);
}
