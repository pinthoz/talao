"""Histories written by older versions open with the current Store, nothing lost."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

# The app's data in a temporary folder, never data/ (the real history).
os.environ["TALAO_DATA"] = str(Path(tempfile.gettempdir()) / "talao-tests")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from store import SCHEMA_VERSION, Store  # noqa: E402

# The layout before the photos moved to their own table (app/store.py at 446f840).
OLD_SCHEMA = """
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
OLD_VIEWS = """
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
# Before user_version 1 there were no duplicate keys.
V0_SCHEMA = OLD_SCHEMA.replace(",\n    photo_key    TEXT,\n    doc_key      TEXT", "")

PHOTO = b"\xff\xd8" + bytes(range(256)) * 400  # ~100 KB, so it spills into overflow pages
THUMB = "data:image/jpeg;base64,/9j/AAAA"


def old_reading(reading_id, company, total, number="", read_at="2026-12-01T10:00:00+00:00"):
    fields = {"company": company, "nif_seller": "500321620", "nif_buyer": "", "invoice_number": number,
              "date": "2026-11-03", "total": total, "iva_amount": "1,00", "address": ""}
    return {"id": reading_id, "when": read_at, "name": f"{reading_id}.jpg", "model": {"id": "v21", "name": "V21"},
            "fields": fields, "items": None, "receipt_category": "alimentação"}


def build_old_db(path, version):
    """Rows as the old Store.save wrote them: the photo and thumbnail in readings."""
    db = sqlite3.connect(path)
    db.executescript(OLD_SCHEMA if version == 1 else V0_SCHEMA)
    rows = [  # (reading, photo, thumb)
        (old_reading("a", "padaria", "2,00", read_at="2026-12-01T10:00:00+00:00"), PHOTO, THUMB),
        (old_reading("b", "padaria", "2,10", read_at="2026-12-01T11:00:00+00:00"), PHOTO, THUMB + "B"),  # same photo
        (old_reading("c", "loja", "10,00", "FS 1/23"), None, ""),
        (old_reading("d", "loja", "10,00", "fs 1/23", read_at="2026-12-02T10:00:00+00:00"), None, THUMB),  # same invoice
        (old_reading("e", "café", "1,00"), b"\xff\xd8other", ""),
    ]
    for reading, photo, thumb in rows:
        f = reading["fields"]
        values = [reading["id"], reading["when"], reading["when"], reading["name"], "v21", f["company"],
                  f["nif_seller"], "2026-11-03", float(f["total"].replace(",", ".")), 1.0, "alimentação", 0,
                  json.dumps(reading, ensure_ascii=False), thumb, photo]
        columns = ("id, read_at, updated_at, name, model_id, company, nif_seller, invoice_date, total_value, "
                   "iva_value, category, edited, data, thumb, photo")
        if version == 1:
            doc_key = "500321620|fs1/23|10.00" if f["invoice_number"] else None
            values += [hashlib.sha1(photo).hexdigest() if photo else None, doc_key]
            columns += ", photo_key, doc_key"
        db.execute(f"INSERT INTO readings ({columns}) VALUES ({', '.join('?' * len(values))})", values)
    if version == 1:
        db.executescript(OLD_VIEWS)
        db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "talao.db"

    def tearDown(self):
        self.dir.cleanup()

    def check(self, store):
        # every reading, photo and thumbnail survived
        for reading_id in "abcde":
            self.assertIsNotNone(store.get(reading_id), reading_id)
        self.assertEqual(store.photo("a"), PHOTO)
        self.assertEqual(store.photo("b"), PHOTO)
        self.assertEqual(store.photo("e"), b"\xff\xd8other")
        self.assertIsNone(store.photo("c"))
        self.assertIsNone(store.photo("d"))
        self.assertEqual(store.get("a")["thumb"], THUMB)
        self.assertEqual(store.get("b")["thumb"], THUMB + "B")
        self.assertEqual(store.get("d")["thumb"], THUMB)
        self.assertEqual(store.get("c")["thumb"], "")
        self.assertTrue(store.get("a")["has_photo"])
        self.assertFalse(store.get("d")["has_photo"])
        self.assertTrue(store.get("d")["has_thumb"])
        self.assertFalse(store.get("e")["has_thumb"])
        self.assertEqual(store.get("a")["fields"]["company"], "padaria")
        # the duplicates are told apart as before: b (the photo of a), d (the invoice of c)
        self.assertEqual(sorted(r["id"] for r in store.all()), ["a", "c", "e"])
        self.assertEqual(store.duplicates(), 2)
        columns = {row[1] for row in store._db.execute("PRAGMA table_info(readings)")}
        self.assertNotIn("photo", columns)
        self.assertNotIn("thumb", columns)
        self.assertEqual(store._db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        # the search looks in the values, folded
        self.assertEqual([r["id"] for r in store.search(q="CAFE")["readings"]], ["e"])
        self.assertEqual(store.search(q="nif")["total"], 0)
        self.assertEqual(store._db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def migrate(self, version):
        build_old_db(self.path, version)
        store = Store(self.path)
        try:
            self.check(store)
        finally:
            store._db.close()
        again = Store(self.path)  # opening it again changes nothing
        try:
            self.check(again)
            # and it keeps working: an edit keeps the photo and thumbnail the old layout had
            edited = again.save({**old_reading("a", "padaria lda", "2,00"), "edited": True})
            self.assertEqual(edited["thumb"], THUMB)
            self.assertEqual(again.photo("a"), PHOTO)
        finally:
            again._db.close()

    def test_from_user_version_1(self):
        self.migrate(1)

    def test_from_before_the_duplicate_keys(self):
        self.migrate(0)

    def test_from_user_version_2(self):
        """The photos already apart, but no search_text: it is filled from each reading."""
        store = Store(self.path)
        store.save({**old_reading("a", "Pão Quente", "2,00"), "items": [{"description": "Broa de Milho"}]})
        store.save(old_reading("b", "loja", "3,00"))
        store._db.execute("ALTER TABLE readings DROP COLUMN search_text")
        store._db.execute("PRAGMA user_version = 2")
        store._db.close()
        store = Store(self.path)
        try:
            self.assertEqual([r["id"] for r in store.search(q="pao quente")["readings"]], ["a"])
            self.assertEqual([r["id"] for r in store.search(q="BROA")["readings"]], ["a"])
            self.assertEqual(store.search(q="total")["total"], 0)
            self.assertEqual(store._db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        finally:
            store._db.close()


if __name__ == "__main__":
    unittest.main()
