"""talão's history: every reading kept on this computer, in SQLite.

One row per reading in `readings`: a few columns copied out of the reading for
searching and sums (company, invoice date, total, VAT, category), the keys that
find the same invoice read twice, the text a search looks in (search_text), and
the full reading as JSON (fields, items, checks, model, timings) last. The
upright photo (JPEG) and a small thumbnail (a data: URL) are in `photos`, so
lists, sums and exports never touch them.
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
import unicodedata
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from api_v1 import IMAGE_TYPES, _amount

DATA_DIR = Path(os.environ.get("TALAO_DATA", Path(__file__).resolve().parents[1] / "data"))
FIELDS = ("company", "nif_seller", "nif_buyer", "invoice_number", "date", "total", "iva_amount", "address")
NO_CATEGORY = "sem categoria"
SORTS = {"date": "COALESCE(invoice_date, substr(read_at, 1, 10))", "read_at": "read_at",
         "total": "total_value", "company": "company"}
SCHEMA_VERSION = 3
# The thumbnails kept: data: URLs of these types only (an SVG could carry a script).
THUMB_PREFIXES = tuple(f"data:{media};base64," for media in IMAGE_TYPES)

# Small columns first and the JSON last: SQLite reads a row from its start, so a
# column after a large value would mean walking that value's overflow pages.
READINGS_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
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
    photo_key    TEXT,
    doc_key      TEXT,
    has_photo    INTEGER NOT NULL DEFAULT 0,
    has_thumb    INTEGER NOT NULL DEFAULT 0,
    is_unique    INTEGER NOT NULL DEFAULT 1,
    search_text  TEXT NOT NULL DEFAULT '',
    data         TEXT NOT NULL
);
"""
SCHEMA = READINGS_TABLE.format(name="readings") + """
CREATE TABLE IF NOT EXISTS photos (
    id    TEXT PRIMARY KEY,
    thumb TEXT NOT NULL DEFAULT '',
    photo BLOB
);
CREATE INDEX IF NOT EXISTS readings_date ON readings (invoice_date);
CREATE INDEX IF NOT EXISTS readings_read_at ON readings (read_at);
CREATE INDEX IF NOT EXISTS readings_company ON readings (company);
"""

# The same invoice read twice (the same photo again, or another photo of it) is
# one invoice: lists, totals and exports only take the readings marked is_unique,
# one of each (the one corrected by hand, else the first read). The others stay
# in the table, so a link to one still opens and "apagar repetidas" can remove
# them. The views say which ones; is_unique keeps their answer, refreshed on every
# write, so reading the history never partitions the whole table.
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
UNIQUE = "is_unique = 1"
# Only the rows whose answer changed are written.
REFRESH_UNIQUE = "UPDATE readings SET is_unique = 1 - is_unique WHERE (id IN (SELECT id FROM unique_ids)) != is_unique"
LIST_COLUMNS = "id, read_at, updated_at, has_photo, has_thumb, data"


def _keys(fields: dict[str, Any], photo: bytes | None) -> tuple[str | None, str | None]:
    """(photo_key, doc_key): what makes two readings the same invoice. The photo's
    hash when there is a photo; the seller's tax ID, the invoice number and the
    total when all three were read (a receipt with no number can only match by photo)."""
    return (hashlib.sha1(photo).hexdigest() if photo else None), _doc_key(fields)


def _doc_key(fields: dict[str, Any]) -> str | None:
    nif = re.sub(r"\D", "", str(fields.get("nif_seller") or ""))
    number = re.sub(r"\s+", "", str(fields.get("invoice_number") or "")).lower()
    total = _amount(str(fields.get("total") or ""))
    return f"{nif}|{number}|{total:.2f}" if nif and number and total is not None else None


def fold(text: str) -> str:
    """Text as the search compares it: no accents, lower case, single spaces
    ("PÃO  de Ló" -> "pao de lo"). The site's store (site/src/server/store.ts) folds the same way."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", text)
                    if not unicodedata.category(char).startswith("M"))
    return " ".join(plain.lower().split())


def search_text(reading: dict[str, Any]) -> str:
    """The values a search looks in (never the JSON's key names, which every
    reading has): the seller, the tax IDs, the invoice number, the items, the
    file name and the category, folded and joined by a space."""
    fields = reading.get("fields") or {}
    values = [fields.get(field) for field in ("company", "nif_seller", "nif_buyer", "invoice_number")]
    values += [item.get("description") for item in reading.get("items") or [] if isinstance(item, dict)]
    values += [reading.get("name"), reading.get("receipt_category")]
    return fold(" ".join(str(value) for value in values if value))


def _like(text: str) -> str:
    """A LIKE pattern for text anywhere (ESCAPE '\\'): its own % and _ match only themselves."""
    return "%" + re.sub(r"([\\%_])", r"\\\1", text) + "%"


class StoreError(ValueError):
    """The reading sent to the history is not one (the caller's error)."""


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
        # Autocommit; every write below opens its own transaction (_write).
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode = WAL")  # readers do not wait for a write
            self._db.execute("PRAGMA synchronous = NORMAL")
            vacuum = self._migrate()
            if vacuum:
                self._db.execute("VACUUM")  # the old table's pages (and photos) go back to the disk

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    # -- the schema ------------------------------------------------------------------
    def _columns(self, table: str) -> set[str]:
        return {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}

    def _migrate(self) -> bool:
        """Create the tables, or bring an older history to this layout (in one
        transaction, so an interrupted start leaves it as it was). Returns True when
        a VACUUM is worth it. Older layouts: the photo and thumbnail in `readings`
        itself (with or without the duplicate keys, added in user_version 1);
        no search_text (before user_version 3)."""
        with self._write() as db:
            old = self._columns("readings")
            if "photo" in old:
                self._move_photos_out(db, old)
                moved = True
            else:
                moved = False
                if old and "search_text" not in old:
                    db.execute("ALTER TABLE readings ADD COLUMN search_text TEXT NOT NULL DEFAULT ''")
            if db.execute("PRAGMA user_version").fetchone()[0] < 3 and old:
                rows = db.execute("SELECT id, data FROM readings").fetchall()
                db.executemany("UPDATE readings SET search_text = ? WHERE id = ?",
                               [(search_text(json.loads(row["data"])), row["id"]) for row in rows])
            db.execute("DROP VIEW IF EXISTS unique_ids")
            db.execute("DROP VIEW IF EXISTS unique_photos")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            for statement in VIEWS.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute(REFRESH_UNIQUE)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return moved

    def _move_photos_out(self, db: sqlite3.Connection, columns: set[str]) -> None:
        if not {"photo_key", "doc_key"} <= columns:  # before user_version 1: no duplicate keys yet
            for column in ("photo_key", "doc_key"):
                if column not in columns:
                    db.execute(f"ALTER TABLE readings ADD COLUMN {column} TEXT")
            columns |= {"photo_key", "doc_key"}
        if db.execute("PRAGMA user_version").fetchone()[0] < 1:
            keys = [(*_keys(json.loads(row["data"]).get("fields") or {}, row["photo"]), row["id"])
                    for row in db.execute("SELECT id, data, photo FROM readings")]
            db.executemany("UPDATE readings SET photo_key = ?, doc_key = ? WHERE id = ?", keys)
        db.execute("DROP TABLE IF EXISTS readings_new")
        db.execute(READINGS_TABLE.format(name="readings_new"))
        db.execute(
            """INSERT INTO readings_new
               (id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date, total_value,
                iva_value, category, edited, photo_key, doc_key, has_photo, has_thumb, is_unique, data)
               SELECT id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date, total_value,
                      iva_value, category, edited, photo_key, doc_key, photo IS NOT NULL,
                      COALESCE(thumb, '') != '', 1, data
               FROM readings""")
        db.execute("""CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, thumb TEXT NOT NULL DEFAULT '',
                                                         photo BLOB)""")
        db.execute("""INSERT OR REPLACE INTO photos (id, thumb, photo)
                      SELECT id, COALESCE(thumb, ''), photo FROM readings
                      WHERE photo IS NOT NULL OR COALESCE(thumb, '') != ''""")
        db.execute("DROP VIEW IF EXISTS unique_ids")
        db.execute("DROP VIEW IF EXISTS unique_photos")
        db.execute("DROP TABLE readings")  # its indexes go with it
        db.execute("ALTER TABLE readings_new RENAME TO readings")

    # -- writing ---------------------------------------------------------------------
    def save(self, reading: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a reading (the page's Reading object, with optional
        photo_base64). An update without a photo or thumbnail keeps the ones it
        had. Returns it as stored, without the photo."""
        if not isinstance(reading, dict) or not str(reading.get("id") or "").strip():
            raise StoreError("A reading needs an id.")
        fields = reading.get("fields")
        if not isinstance(fields, dict):
            raise StoreError("A reading needs its fields.")
        model = reading.get("model")
        if model is not None and not isinstance(model, dict):
            raise StoreError("The reading's model must be an object.")
        category = reading.get("receipt_category")
        if category is not None and not isinstance(category, str):
            raise StoreError("The reading's category must be text.")
        reading = dict(reading)
        photo_text = reading.pop("photo_base64", None)
        photo = None
        if photo_text:
            try:
                photo = base64.b64decode(str(photo_text).split(",", 1)[-1], validate=False) or None
            except (binascii.Error, ValueError) as error:
                raise StoreError("photo_base64 is not valid base64.") from error
        thumb = str(reading.pop("thumb", "") or "")
        if thumb and not thumb.startswith(THUMB_PREFIXES):
            raise StoreError("The thumbnail must be a JPEG, PNG or WebP data: URL.")
        for key in ("has_photo", "has_thumb", "duplicate", "updated_at"):  # the store's own answers
            reading.pop(key, None)
        reading["fields"] = {field: str(fields.get(field) or "") for field in FIELDS}
        reading_id = str(reading["id"])
        read_at = str(reading.get("when") or _now())
        doc_key = _doc_key(reading["fields"])
        with self._lock, self._write() as db:
            existing = db.execute("SELECT photo_key, has_photo, has_thumb FROM readings WHERE id = ?",
                                  (reading_id,)).fetchone()
            photo_key = hashlib.sha1(photo).hexdigest() if photo else (existing["photo_key"] if existing else None)
            has_photo = photo is not None or bool(existing and existing["has_photo"])
            if thumb and existing and existing["has_thumb"]:
                same = db.execute("SELECT thumb = ? FROM photos WHERE id = ?", (thumb, reading_id)).fetchone()
                if same and same[0]:
                    thumb = ""  # unchanged: leave the row (and its photo) alone
            has_thumb = bool(thumb) or bool(existing and existing["has_thumb"])
            db.execute(
                """INSERT INTO readings
                   (id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date, total_value,
                    iva_value, category, edited, photo_key, doc_key, has_photo, has_thumb, search_text, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     read_at = excluded.read_at, updated_at = excluded.updated_at, name = excluded.name,
                     model_id = excluded.model_id, company = excluded.company, nif_seller = excluded.nif_seller,
                     invoice_date = excluded.invoice_date, total_value = excluded.total_value,
                     iva_value = excluded.iva_value, category = excluded.category, edited = excluded.edited,
                     photo_key = excluded.photo_key, doc_key = excluded.doc_key, has_photo = excluded.has_photo,
                     has_thumb = excluded.has_thumb, search_text = excluded.search_text, data = excluded.data""",
                (reading_id, read_at, _now(), str(reading.get("name") or ""), str((model or {}).get("id") or ""),
                 reading["fields"]["company"], reading["fields"]["nif_seller"], _iso_date(reading["fields"]["date"]),
                 _amount(reading["fields"]["total"]), _amount(reading["fields"]["iva_amount"]),
                 category or None, int(bool(reading.get("edited"))), photo_key, doc_key,
                 int(has_photo), int(has_thumb), search_text(reading), json.dumps(reading, ensure_ascii=False)))
            if photo is not None and thumb:
                db.execute("""INSERT INTO photos (id, thumb, photo) VALUES (?, ?, ?) ON CONFLICT(id)
                              DO UPDATE SET thumb = excluded.thumb, photo = excluded.photo""",
                           (reading_id, thumb, photo))
            elif photo is not None:
                db.execute("INSERT INTO photos (id, photo) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET photo = excluded.photo",
                           (reading_id, photo))
            elif thumb:
                db.execute("INSERT INTO photos (id, thumb) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET thumb = excluded.thumb",
                           (reading_id, thumb))
            db.execute(REFRESH_UNIQUE)
            kept = db.execute("SELECT is_unique FROM readings WHERE id = ?", (reading_id,)).fetchone()[0]
        saved = self.get(reading_id)
        if saved is not None and not kept:
            saved["duplicate"] = True  # the same invoice was already in the history
        return saved  # type: ignore[return-value]

    def delete(self, reading_id: str) -> bool:
        with self._lock, self._write() as db:
            deleted = db.execute("DELETE FROM readings WHERE id = ?", (reading_id,)).rowcount
            db.execute("DELETE FROM photos WHERE id = ?", (reading_id,))
            if deleted:
                db.execute(REFRESH_UNIQUE)
        return bool(deleted)

    def duplicates(self) -> int:
        """How many readings the lists leave out because the invoice is already there."""
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM readings WHERE is_unique = 0").fetchone()[0]

    def delete_duplicates(self) -> int:
        """Remove the readings the lists leave out (their photos too)."""
        with self._lock:
            with self._write() as db:
                deleted = db.execute("DELETE FROM readings WHERE is_unique = 0").rowcount
                db.execute("DELETE FROM photos WHERE id NOT IN (SELECT id FROM readings)")
                db.execute(REFRESH_UNIQUE)
            self._db.execute("VACUUM")
        return deleted

    def delete_all(self) -> int:
        with self._lock:
            with self._write() as db:
                deleted = db.execute("DELETE FROM readings").rowcount
                db.execute("DELETE FROM photos")
            self._db.execute("VACUUM")
        return deleted

    # -- reading ---------------------------------------------------------------------
    @staticmethod
    def _reading(row: sqlite3.Row, thumb: str = "") -> dict[str, Any]:
        reading = json.loads(row["data"])
        reading.update({"id": row["id"], "when": row["read_at"], "thumb": thumb,
                        "has_photo": bool(row["has_photo"]), "has_thumb": bool(row["has_thumb"]),
                        "updated_at": row["updated_at"]})
        return reading

    def get(self, reading_id: str) -> dict[str, Any] | None:
        """One reading, with its thumbnail (not its photo)."""
        with self._lock:
            row = self._db.execute(f"SELECT {LIST_COLUMNS} FROM readings WHERE id = ?", (reading_id,)).fetchone()
            thumb = self._db.execute("SELECT thumb FROM photos WHERE id = ?", (reading_id,)).fetchone() if row else None
        return self._reading(row, thumb["thumb"] if thumb else "") if row else None

    def photo(self, reading_id: str) -> bytes | None:
        with self._lock:
            row = self._db.execute("SELECT photo FROM photos WHERE id = ?", (reading_id,)).fetchone()
        return row["photo"] if row and row["photo"] is not None else None

    def thumb(self, reading_id: str) -> str | None:
        """The thumbnail as stored (a data: URL), or None."""
        with self._lock:
            row = self._db.execute("SELECT thumb FROM photos WHERE id = ?", (reading_id,)).fetchone()
        return row["thumb"] if row and row["thumb"] else None

    def _where(self, q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> tuple[str, list[Any]]:
        clauses, values = [UNIQUE], []
        if fold(q):
            clauses.append("search_text LIKE ? ESCAPE '\\'")
            values.append(_like(fold(q)))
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

    @staticmethod
    def _order(sort: str, order: str) -> str:
        direction = "ASC" if order == "asc" else "DESC"
        return f" ORDER BY {SORTS.get(sort, SORTS['date'])} {direction}, read_at DESC, id {direction}"

    def search(self, q: str = "", category: str = "", date_from: str = "", date_to: str = "",
               sort: str = "date", order: str = "desc", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """A page of the history. The rows carry has_thumb, not the thumbnail
        (GET /api/readings/{id}/thumb serves it)."""
        where, values = self._where(q, category, date_from, date_to)
        with self._lock:
            total, amount = self._db.execute(f"SELECT COUNT(*), SUM(total_value) FROM readings{where}", values).fetchone()
            rows = self._db.execute(
                f"SELECT {LIST_COLUMNS} FROM readings{where}{self._order(sort, order)} LIMIT ? OFFSET ?",
                [*values, max(1, min(int(limit), 500)), max(0, int(offset))]).fetchall()
        return {"total": total, "sum": round(amount or 0.0, 2), "readings": [self._reading(row) for row in rows]}

    def count(self) -> int:
        with self._lock:
            return self._db.execute(f"SELECT COUNT(*) FROM readings WHERE {UNIQUE}").fetchone()[0]

    def all(self, q: str = "", category: str = "", date_from: str = "", date_to: str = "",
            sort: str = "date", order: str = "desc") -> list[dict[str, Any]]:
        """Every reading that matches, in one query (no photos, no thumbnails)."""
        where, values = self._where(q, category, date_from, date_to)
        with self._lock:
            rows = self._db.execute(f"SELECT {LIST_COLUMNS} FROM readings{where}{self._order(sort, order)}",
                                    values).fetchall()
        readings = [self._reading(row) for row in rows]
        for reading in readings:
            reading.pop("thumb", None)
        return readings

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
            split = self._split_by_category(reading, value)
            for category, amount in split:
                by_category[category][0] += amount
            for category in {c for c, _ in split}:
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
