import base64
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from store import NO_CATEGORY, Store, StoreError, _iso_date  # noqa: E402


def reading(reading_id, company, total, date="2026-11-03", category="alimentação", items=None, **extra):
    return {
        "id": reading_id, "when": "2026-12-01T10:00:00Z", "name": f"{reading_id}.jpg",
        "model": {"id": "v21", "name": "V21"},
        "fields": {"company": company, "nif_seller": "500321620", "date": date, "total": total, "iva_amount": "1,00"},
        "items": items, "receipt_category": category, "thumb": "data:image/jpeg;base64,AAAA", **extra,
    }


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.dir.name) / "talao.db")

    def tearDown(self):
        self.store._db.close()
        self.dir.cleanup()

    def test_save_get_update_delete(self):
        photo = base64.b64encode(b"\xff\xd8jpeg").decode()
        saved = self.store.save(reading("a", "café central", "2,90", photo_base64=photo))
        self.assertTrue(saved["has_photo"])
        self.assertEqual(self.store.photo("a"), b"\xff\xd8jpeg")
        # an edit without a photo keeps the photo and the thumbnail
        edited = self.store.save({**reading("a", "café central lda", "2,90"), "thumb": "", "edited": True})
        self.assertEqual(edited["fields"]["company"], "café central lda")
        self.assertTrue(edited["has_photo"])
        self.assertEqual(edited["thumb"], "data:image/jpeg;base64,AAAA")
        self.assertTrue(self.store.delete("a"))
        self.assertIsNone(self.store.get("a"))
        self.assertFalse(self.store.delete("a"))

    def test_lists_and_exports_carry_no_thumbnails(self):
        photo = base64.b64encode(b"\xff\xd8jpeg").decode()
        self.store.save(reading("a", "café", "2,90", photo_base64=photo))
        self.store.save({**reading("b", "bp", "50,00"), "thumb": ""})
        rows = {r["id"]: r for r in self.store.search()["readings"]}
        self.assertEqual(rows["a"]["thumb"], "")
        self.assertTrue(rows["a"]["has_thumb"])
        self.assertTrue(rows["a"]["has_photo"])
        self.assertFalse(rows["b"]["has_thumb"])
        self.assertFalse(rows["b"]["has_photo"])
        self.assertEqual(self.store.get("a")["thumb"], "data:image/jpeg;base64,AAAA")  # one reading has it
        self.assertEqual(self.store.thumb("a"), "data:image/jpeg;base64,AAAA")
        self.assertIsNone(self.store.thumb("b"))
        for row in self.store.all():
            self.assertNotIn("thumb", row)
            self.assertNotIn("photo_base64", row)

    def test_all_is_one_stable_order(self):
        for index in range(7):  # the same date and the same time: the id decides
            self.store.save({**reading(f"r{index}", "loja", "1,00"), "when": "2026-12-01T10:00:00Z"})
        self.assertEqual([r["id"] for r in self.store.all(order="asc")], [f"r{i}" for i in range(7)])
        pages = [r["id"] for offset in range(0, 7, 3) for r in self.store.search(limit=3, offset=offset)["readings"]]
        self.assertEqual(pages, [f"r{i}" for i in reversed(range(7))])

    def test_rejects_readings_without_id_or_fields(self):
        with self.assertRaises(StoreError):
            self.store.save({"fields": {}})
        with self.assertRaises(StoreError):
            self.store.save({"id": "x"})
        with self.assertRaises(StoreError):
            self.store.save({**reading("x", "a", "1,00"), "model": "v21"})
        with self.assertRaises(StoreError):
            self.store.save({**reading("x", "a", "1,00"), "receipt_category": ["casa"]})

    def test_search_filters_and_sorts(self):
        self.store.save(reading("a", "café central", "2,90", date="2026-10-05", category="restauração"))
        self.store.save(reading("b", "continente", "45,10", date="2026-11-20"))
        self.store.save(reading("c", "bp", "60,00", date="2026-11-02", category="transportes"))
        self.assertEqual([r["id"] for r in self.store.search()["readings"]], ["b", "c", "a"])
        self.assertEqual([r["id"] for r in self.store.search(sort="total", order="desc")["readings"]], ["c", "b", "a"])
        self.assertEqual([r["id"] for r in self.store.search(q="contin")["readings"]], ["b"])
        self.assertEqual([r["id"] for r in self.store.search(category="transportes")["readings"]], ["c"])
        nov = self.store.search(date_from="2026-11-01", date_to="2026-11-30")
        self.assertEqual(nov["total"], 2)

    def test_stats_split_items_by_category_and_scale_to_the_total(self):
        items = [{"description": "pão", "amount": "6,00", "category": "alimentação"},
                 {"description": "detergente", "amount": "4,00", "category": "casa"}]
        # the lines add up to 10,00 but a discount brought the total to 8,00
        self.store.save(reading("a", "continente", "8,00", date="2026-11-03", items=items))
        self.store.save(reading("b", "bp", "50,00", date="2026-12-01", category="transportes"))
        self.store.save(reading("c", "?", "2,00", date="", category=None))
        stats = self.store.stats()
        self.assertEqual(stats["count"], 3)
        self.assertEqual(stats["total"], 60.0)
        categories = {row["category"]: row["total"] for row in stats["by_category"]}
        self.assertEqual(categories, {"transportes": 50.0, "alimentação": 4.8, "casa": 3.2, NO_CATEGORY: 2.0})
        months = {row["month"]: row["total"] for row in stats["by_month"]}
        self.assertEqual(months["2026-11"], 8.0)
        days = {row["day"]: (row["total"], row["count"]) for row in stats["by_day"]}
        self.assertEqual(days["2026-11-03"], (8.0, 1))
        self.assertEqual([row["day"] for row in stats["by_day"]], sorted(days))
        self.assertEqual(stats["top_companies"][0]["company"], "bp")
        self.assertEqual(self.store.stats(date_from="2026-12-01")["total"], 52.0)  # b, and c read on 2026-12-01

    def numbered(self, reading_id, number="FS 1/23", total="10,00", **extra):
        item = reading(reading_id, "loja", total, **extra)
        item["fields"]["invoice_number"] = number
        return item

    def test_the_same_invoice_read_again_is_not_counted_twice(self):
        self.assertNotIn("duplicate", self.store.save(self.numbered("a")))
        # same seller, number and total: another reading (or another photo) of it
        again = self.store.save(self.numbered("b", number="fs 1/23"))
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.store.search()["total"], 1)
        self.assertEqual(self.store.stats()["total"], 10.0)
        self.assertEqual(Store.to_csv(self.store.all()).count("\r\n"), 2)  # the header and one invoice
        self.assertIsNotNone(self.store.get("b"))  # a link to the copy still opens
        # another total is another invoice, and so is another number
        self.assertNotIn("duplicate", self.store.save(self.numbered("c", total="12,00")))
        self.assertNotIn("duplicate", self.store.save(self.numbered("d", number="FS 2/23")))
        self.assertEqual(self.store.search()["total"], 3)

    def test_the_same_photo_is_the_same_invoice(self):
        photo = base64.b64encode(b"\xff\xd8same").decode()
        self.store.save(reading("a", "padaria", "2,00", photo_base64=photo))  # no invoice number
        self.assertTrue(self.store.save(reading("b", "padaria", "2,10", photo_base64=photo))["duplicate"])
        # no number and no photo: nothing says they are the same, so both count
        self.store.save(reading("c", "café", "1,00"))
        self.assertNotIn("duplicate", self.store.save(reading("d", "café", "1,00")))
        self.assertEqual(self.store.search()["total"], 3)

    def test_the_corrected_copy_is_the_one_that_stays(self):
        self.store.save(self.numbered("a"))
        self.store.save({**self.numbered("b"), "edited": True})
        self.assertEqual([r["id"] for r in self.store.search()["readings"]], ["b"])

    def test_repeated_readings_can_be_deleted(self):
        self.store.save(self.numbered("a"))
        self.store.save(self.numbered("b"))
        self.assertEqual(self.store.duplicates(), 1)
        self.assertEqual(self.store.delete_duplicates(), 1)
        self.assertEqual((self.store.duplicates(), self.store.search()["total"]), (0, 1))
        self.assertIsNotNone(self.store.get("a"))

    def test_csv(self):
        items = [{"description": "pão", "quantity": "1", "amount": "1,20", "category": "alimentação"}]
        self.store.save(reading("a", "padaria; do largo", "1,20", items=items))
        receipts = Store.to_csv(self.store.all())
        self.assertTrue(receipts.startswith("﻿data;emitente"))
        self.assertIn('"padaria; do largo"', receipts)
        self.assertIn("pão;1;1,20;alimentação", Store.to_csv(self.store.all(), with_items=True))

    def test_iso_date(self):
        self.assertEqual(_iso_date("03-11-2026"), "2026-11-03")
        self.assertEqual(_iso_date("2026/1/5"), "2026-01-05")
        self.assertIsNone(_iso_date("2026-13-40"))
        self.assertIsNone(_iso_date(""))


if __name__ == "__main__":
    unittest.main()
