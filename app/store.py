"""talão's history: every reading kept on this computer, in SQLite.

One row per reading: the full reading as JSON (fields, items, checks, model,
timings), a few columns copied out of it for searching and sums (company, invoice
date, total, VAT, category), a small thumbnail and the upright photo as JPEG.
The file is data/talao.db (or TALAO_DATA/talao.db); nothing leaves the computer.

Spending by category comes from the item lines when there are any (scaled so
they add up to the receipt's total, which discounts can lower), otherwise from
the receipt's own category.
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from api_v1 import _amount

DATA_DIR = Path(os.environ.get("TALAO_DATA", Path(__file__).resolve().parents[1] / "data"))
FIELDS = ("company", "nif_seller", "nif_buyer", "invoice_number", "date", "total", "iva_amount", "address")
NO_CATEGORY = "sem categoria"
SORTS = {"date": "COALESCE(invoice_date, substr(read_at, 1, 10))", "read_at": "read_at",
         "total": "total_value", "company": "company"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id           TEXT PRIMARY KEY,
    read_at      TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    model_id     TEXT NOT NULL DEFAULT '',
    company      TEXT NOT NULL DEFAULT '',
    nif_seller   TEXT NOT NULL DEFAULT '',
    invoice_date TEXT,
    total_value  REAL,
    iva_value    REAL,
    category     TEXT,
    edited       INTEGER NOT NULL DEFAULT 0,
    data         TEXT NOT NULL,
    thumb        TEXT NOT NULL DEFAULT '',
    photo        BLOB,
    photo_key    TEXT,
    doc_key      TEXT
);
CREATE INDEX IF NOT EXISTS readings_date ON readings (invoice_date);
CREATE INDEX IF NOT EXISTS readings_read_at ON readings (read_at);
CREATE INDEX IF NOT EXISTS readings_company ON readings (company);
"""

# The same invoice read twice (the same photo again, or another photo of it) is
# one invoice: lists, totals and exports only take the ids in unique_ids, one of
# each (the one corrected by hand, else the first read). The others stay in the
# table, so a link to one still opens and "apagar repetidas" can remove them.
# The views carry no photos or JSON, so they are cheap.
VIEWS = """
DROP VIEW IF EXISTS unique_ids;
DROP VIEW IF EXISTS unique_photos;
CREATE VIEW unique_photos AS SELECT id, read_at, edited, doc_key FROM (
    SELECT id, read_at, edited, doc_key,
           ROW_NUMBER() OVER (PARTITION BY COALESCE(photo_key, id) ORDER BY edited DESC, read_at, id) AS rn
    FROM readings) WHERE rn = 1;
CREATE VIEW unique_ids AS SELECT id FROM (
    SELECT id, ROW_NUMBER() OVER (PARTITION BY COALESCE(doc_key, id) ORDER BY edited DESC, read_at, id) AS rn
    FROM unique_photos) WHERE rn = 1;
"""
UNIQUE = "id IN (SELECT id FROM unique_ids)"


def _keys(fields: dict[str, Any], photo: bytes | None) -> tuple[str | None, str | None]:
    """(photo_key, doc_key): what makes two readings the same invoice. The photo's
    hash when there is a photo; the seller's tax ID, the invoice number and the
    total when all three were read (a receipt with no number can only match by photo)."""
    photo_key = hashlib.sha1(photo).hexdigest() if photo else None
    nif = re.sub(r"\D", "", str(fields.get("nif_seller") or ""))
    number = re.sub(r"\s+", "", str(fields.get("invoice_number") or "")).lower()
    total = _amount(str(fields.get("total") or ""))
    doc_key = f"{nif}|{number}|{total:.2f}" if nif and number and total is not None else None
    return photo_key, doc_key


class StoreError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_date(value: str) -> str | None:
    """The invoice date as YYYY-MM-DD when it is a real date (also from DD-MM-YYYY)."""
    text = str(value or "").strip()
    for pattern, order in ((r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", (0, 1, 2)),
                           (r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", (2, 1, 0))):
        match = re.fullmatch(pattern, text)
        if match:
            parts = [int(part) for part in match.groups()]
            try:
                return datetime(parts[order[0]], parts[order[1]], parts[order[2]]).strftime("%Y-%m-%d")
            except ValueError:
                return None
    return None


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DATA_DIR / "talao.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._migrate()
            self._db.executescript(VIEWS)
            self._db.commit()

    def _migrate(self) -> None:
        """Histories made before the duplicate keys get them (once)."""
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(readings)")}
        for column in ("photo_key", "doc_key"):
            if column not in columns:
                self._db.execute(f"ALTER TABLE readings ADD COLUMN {column} TEXT")
        if self._db.execute("PRAGMA user_version").fetchone()[0] < 1:
            for row in self._db.execute("SELECT id, data, photo FROM readings").fetchall():
                photo_key, doc_key = _keys(json.loads(row["data"]).get("fields") or {}, row["photo"])
                self._db.execute("UPDATE readings SET photo_key = ?, doc_key = ? WHERE id = ?", (photo_key, doc_key, row["id"]))
            self._db.execute("PRAGMA user_version = 1")

    # -- writing ---------------------------------------------------------------------
    def save(self, reading: dict[str, Any]) -> dict[str, Any]:
        """Insert or replace a reading (the page's Reading object, with optional
        photo_base64). Returns it as stored, without the photo."""
        if not isinstance(reading, dict) or not str(reading.get("id") or "").strip():
            raise StoreError("A reading needs an id.")
        fields = reading.get("fields")
        if not isinstance(fields, dict):
            raise StoreError("A reading needs its fields.")
        reading = dict(reading)
        photo_text = reading.pop("photo_base64", None)
        photo = None
        if photo_text:
            try:
                photo = base64.b64decode(str(photo_text).split(",", 1)[-1], validate=False)
            except (binascii.Error, ValueError) as error:
                raise StoreError("photo_base64 is not valid base64.") from error
        thumb = str(reading.pop("thumb", "") or "")
        reading["fields"] = {field: str(fields.get(field) or "") for field in FIELDS}
        reading_id = str(reading["id"])
        read_at = str(reading.get("when") or _now())
        with self._lock:
            existing = self._db.execute("SELECT photo, thumb FROM readings WHERE id = ?", (reading_id,)).fetchone()
            if existing and photo is None:
                photo = existing["photo"]  # an edit keeps the photo it had
            if existing and not thumb:
                thumb = existing["thumb"]
            self._db.execute(
                """INSERT OR REPLACE INTO readings
                   (id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date,
                    total_value, iva_value, category, edited, data, thumb, photo, photo_key, doc_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (reading_id, read_at, _now(), str(reading.get("name") or ""),
                 str((reading.get("model") or {}).get("id") or ""),
                 reading["fields"]["company"], reading["fields"]["nif_seller"], _iso_date(reading["fields"]["date"]),
                 _amount(reading["fields"]["total"]), _amount(reading["fields"]["iva_amount"]),
                 reading.get("receipt_category") or None, int(bool(reading.get("edited"))),
                 json.dumps(reading, ensure_ascii=False), thumb, photo, *_keys(reading["fields"], photo)))
            self._db.commit()
            kept = self._db.execute("SELECT 1 FROM unique_ids WHERE id = ?", (reading_id,)).fetchone()
        saved = self.get(reading_id)
        if saved is not None and not kept:
            saved["duplicate"] = True  # the same invoice was already in the history
        return saved  # type: ignore[return-value]

    def delete(self, reading_id: str) -> bool:
        with self._lock:
            deleted = self._db.execute("DELETE FROM readings WHERE id = ?", (reading_id,)).rowcount
            self._db.commit()
        return bool(deleted)

    def duplicates(self) -> int:
        """How many readings the lists leave out because the invoice is already there."""
        with self._lock:
            return self._db.execute("SELECT (SELECT COUNT(*) FROM readings) - (SELECT COUNT(*) FROM unique_ids)").fetchone()[0]

    def delete_duplicates(self) -> int:
        """Remove the readings the lists leave out (their photos too)."""
        with self._lock:
            deleted = self._db.execute("DELETE FROM readings WHERE id NOT IN (SELECT id FROM unique_ids)").rowcount
            self._db.commit()
            self._db.execute("VACUUM")
        return deleted

    def delete_all(self) -> int:
        with self._lock:
            deleted = self._db.execute("DELETE FROM readings").rowcount
            self._db.commit()
            self._db.execute("VACUUM")
        return deleted

    # -- reading ---------------------------------------------------------------------
    @staticmethod
    def _reading(row: sqlite3.Row) -> dict[str, Any]:
        reading = json.loads(row["data"])
        reading.update({"id": row["id"], "when": row["read_at"], "thumb": row["thumb"],
                        "has_photo": row["photo"] is not None, "updated_at": row["updated_at"]})
        return reading

    def get(self, reading_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM readings WHERE id = ?", (reading_id,)).fetchone()
        return self._reading(row) if row else None

    def photo(self, reading_id: str) -> bytes | None:
        with self._lock:
            row = self._db.execute("SELECT photo FROM readings WHERE id = ?", (reading_id,)).fetchone()
        return row["photo"] if row and row["photo"] is not None else None

    def _where(self, q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> tuple[str, list[Any]]:
        clauses, values = [UNIQUE], []
        if q.strip():
            clauses.append("(company LIKE ? OR nif_seller LIKE ? OR name LIKE ? OR data LIKE ?)")
            like = f"%{q.strip()}%"
            values += [like, like, like, like]
        if category:
            if category == NO_CATEGORY:
                clauses.append("category IS NULL")
            else:
                clauses.append("category = ?")
                values.append(category)
        day = SORTS["date"]
        if date_from:
            clauses.append(f"{day} >= ?")
            values.append(date_from)
        if date_to:
            clauses.append(f"{day} <= ?")
            values.append(date_to)
        return " WHERE " + " AND ".join(clauses), values

    def search(self, q: str = "", category: str = "", date_from: str = "", date_to: str = "",
               sort: str = "date", order: str = "desc", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        where, values = self._where(q, category, date_from, date_to)
        direction = "ASC" if order == "asc" else "DESC"
        column = SORTS.get(sort, SORTS["date"])
        with self._lock:
            total, amount = self._db.execute(f"SELECT COUNT(*), SUM(total_value) FROM readings{where}", values).fetchone()
            rows = self._db.execute(
                f"SELECT * FROM readings{where} ORDER BY {column} {direction}, read_at DESC LIMIT ? OFFSET ?",
                [*values, max(1, min(int(limit), 500)), max(0, int(offset))]).fetchall()
        return {"total": total, "sum": round(amount or 0.0, 2), "readings": [self._reading(row) for row in rows]}

    def all(self, **filters: Any) -> list[dict[str, Any]]:
        out, offset = [], 0
        while True:
            page = self.search(**filters, limit=500, offset=offset)
            out += page["readings"]
            offset += 500
            if offset >= page["total"]:
                return out

    # -- spending ----------------------------------------------------------------------
    def stats(self, date_from: str = "", date_to: str = "") -> dict[str, Any]:
        readings = self.all(date_from=date_from, date_to=date_to, sort="date", order="asc")
        total = iva = 0.0
        by_category: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])  # amount, receipts
        by_month: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
        by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
        by_company: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
        days: list[str] = []
        for reading in readings:
            value = _amount(reading["fields"]["total"]) or 0.0
            total += value
            iva += _amount(reading["fields"]["iva_amount"]) or 0.0
            day = _iso_date(reading["fields"]["date"]) or reading["when"][:10]
            days.append(day)
            by_month[day[:7]][0] += value
            by_month[day[:7]][1] += 1
            by_day[day][0] += value
            by_day[day][1] += 1
            company = reading["fields"]["company"].strip() or "sem emitente"
            by_company[company][0] += value
            by_company[company][1] += 1
            for category, amount in self._split_by_category(reading, value):
                by_category[category][0] += amount
            for category in {c for c, _ in self._split_by_category(reading, value)}:
                by_category[category][1] += 1

        def rows(table: dict[str, list[float]], key: str) -> list[dict[str, Any]]:
            return [{key: name, "total": round(amount, 2), "count": int(count)}
                    for name, (amount, count) in table.items()]

        months = sorted(rows(by_month, "month"), key=lambda row: row["month"])
        return {
            "count": len(readings),
            "total": round(total, 2),
            "iva": round(iva, 2),
            "average": round(total / len(readings), 2) if readings else 0.0,
            "first_date": min(days) if days else None,
            "last_date": max(days) if days else None,
            "by_category": sorted(rows(by_category, "category"), key=lambda row: -row["total"]),
            "by_month": months,
            "by_day": sorted(rows(by_day, "day"), key=lambda row: row["day"]),
            "top_companies": sorted(rows(by_company, "company"), key=lambda row: -row["total"])[:10],
        }

    @staticmethod
    def _split_by_category(reading: dict[str, Any], total: float) -> list[tuple[str, float]]:
        items = reading.get("items") or []
        lines = [(item.get("category") or NO_CATEGORY, _amount(item.get("amount")) or 0.0) for item in items]
        lines = [(category, amount) for category, amount in lines if amount > 0]
        line_sum = sum(amount for _, amount in lines)
        if lines and total > 0:
            scale = total / line_sum  # discounts after the lines lower the total
            return [(category, amount * scale) for category, amount in lines]
        return [(reading.get("receipt_category") or NO_CATEGORY, total)]

    # -- export -------------------------------------------------------------------------
    @staticmethod
    def to_csv(readings: Iterable[dict[str, Any]], with_items: bool = False) -> str:
        """Semicolon CSV (Portuguese Excel), one row per reading or per item line."""
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
        head = ["data", "emitente", "nif emitente", "nif cliente", "fatura nº", "total", "iva", "categoria", "ficheiro", "lido em"]
        writer.writerow(head + (["artigo", "quantidade", "valor", "categoria do artigo"] if with_items else []))
        for reading in readings:
            f = reading["fields"]
            base = [f["date"], f["company"], f["nif_seller"], f["nif_buyer"], f["invoice_number"], f["total"],
                    f["iva_amount"], reading.get("receipt_category") or "", reading.get("name", ""), reading["when"]]
            items = reading.get("items") or []
            if with_items and items:
                for item in items:
                    writer.writerow(base + [item.get("description", ""), item.get("quantity", ""),
                                            item.get("amount", ""), item.get("category", "")])
            else:
                writer.writerow(base + (["", "", "", ""] if with_items else []))
        return "﻿" + out.getvalue()
