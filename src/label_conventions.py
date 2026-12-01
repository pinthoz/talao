"""Label conventions for company and invoice number, and the audit that finds labels breaking them.

Conventions (decided 2026-11-24):

* ``company`` is the name as it appears on the image (trade name or legal name,
  whichever the receipt shows), in one canonical format: lowercase, single
  spaces, no space before a comma and one after it, legal forms without dots
  ("sa", "lda", "epe", "sgps", "crl"), and no trailing punctuation. Accents and
  internal punctuation are kept.
* ``invoice_number`` is the full document ID as printed (type, series, number,
  e.g. "FT 2019A17/679"); when a receipt prints only a number, that number.

Format changes are deterministic and applied automatically. When one seller tax
ID has different names on different images, or an invoice number has no series,
only the image can tell which is right, so the audit lists those cases for
review instead of changing them.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Iterable

LEGAL_FORMS = (
    (re.compile(r"\bs\.\s?g\.\s?p\.\s?s\b\.?"), "sgps"),
    (re.compile(r"\be\.\s?p\.\s?e\b\.?"), "epe"),
    (re.compile(r"\bc\.\s?r\.\s?l\b\.?"), "crl"),
    (re.compile(r"\bs\.\s?a\b\.?"), "sa"),
    (re.compile(r"\bl\.\s?da\b\.?"), "lda"),
)


def normalize_company_format(value: Any) -> str:
    """Apply the canonical company format without changing which company is named."""

    text = unicodedata.normalize("NFC", str(value or "")).lower().strip()
    text = re.sub(r"\s+", " ", text)
    for pattern, replacement in LEGAL_FORMS:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+([,;:])", r"\1", text)
    text = re.sub(r"([,;])(?=\S)", r"\1 ", text)
    text = re.sub(r"[\s.,;:]+$", "", text)
    return re.sub(r"\s+", " ", text).strip()


def invoice_number_needs_review(value: Any) -> bool:
    """A document ID without "/" may be incomplete or in another convention."""

    text = str(value or "").strip()
    return bool(text) and "/" not in text


def _seller_nif(label: dict[str, Any]) -> str:
    digits = re.sub(r"\D", "", str(label.get("nif_seller") or ""))
    return digits if len(digits) == 9 else ""


def item_id(sample_id: str, field: str, current: str) -> str:
    """Stable ID: a decision applies only to the label value it was made for."""

    digest = hashlib.sha256(f"{sample_id}\x1f{field}\x1f{current}".encode("utf-8")).hexdigest()
    return digest[:16]


def apply_label_conventions(
    sample_id: str, label: dict[str, Any], decisions: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, str]], list[str]]:
    """Return the label with the canonical company format and the reviewed values.

    ``decisions`` is data/label_convention_decisions.json, keyed by ``item_id``.
    A decision applies only to the exact value it was made for, so a label that
    changed after the review is not silently overwritten. Returns the new label,
    the changes, and the decision IDs used.
    """

    label = dict(label)
    changes: list[dict[str, str]] = []
    used: list[str] = []
    # The same keys as audit_labels uses.
    current = {
        "company": normalize_company_format(label.get("company")),
        "invoice_number": str(label.get("invoice_number") or "").strip(),
    }
    for field, value in current.items():
        key = item_id(sample_id, field, value)
        decision = decisions.get(key)
        if decision is not None:
            if (decision["sample_id"], decision["field"], decision["from"]) != (sample_id, field, value):
                raise ValueError(f"Decision {key} does not match {sample_id} {field}")
            used.append(key)
            value = str(decision["to"])
        value = " ".join(value.split())
        if field == "company":
            value = normalize_company_format(value)
        original = str(label.get(field) or "")
        if value != original:
            reason = "review" if decision is not None and decision["decision"] == "change" else "format"
            changes.append({"field": field, "from": original, "to": value, "reason": reason})
            label[field] = value
    return label, changes, used


def audit_labels(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Return automatic format fixes and the cases that need a human decision.

    Each row has ``sample_id``, ``split``, ``image`` and ``label`` (the field dict).
    """

    rows = list(rows)
    format_fixes = []
    names_by_nif: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        company = row["label"].get("company") or ""
        formatted = normalize_company_format(company)
        if company and formatted != company:
            format_fixes.append({"sample_id": row["sample_id"], "split": row["split"], "from": company, "to": formatted})
        nif = _seller_nif(row["label"])
        if nif and formatted:
            names_by_nif[nif][formatted] += 1

    review = []
    for row in rows:
        label = row["label"]
        company = normalize_company_format(label.get("company") or "")
        nif = _seller_nif(label)
        if company and nif and len(names_by_nif[nif]) > 1:
            # Every image of the group is listed: the same seller can print a
            # different name on different receipts, so no value is assumed right.
            review.append({
                "field": "company",
                "reason": "different_names_same_seller",
                "proposal": company,
                "other_labels": sorted(set(names_by_nif[nif]) - {company}),
                "current": company,
            })
        invoice = str(label.get("invoice_number") or "").strip()
        if invoice_number_needs_review(invoice):
            review.append({
                "field": "invoice_number",
                "reason": "no_document_series",
                "proposal": "",
                "other_labels": [],
                "current": invoice,
            })
        for item in review:
            if "sample_id" not in item:
                item.update(
                    id=item_id(row["sample_id"], item["field"], item["current"]),
                    sample_id=row["sample_id"],
                    split=row["split"],
                    image=row["image"],
                    nif_seller=nif,
                )
    return {"format_fixes": format_fixes, "review": review}
