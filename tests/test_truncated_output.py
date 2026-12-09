"""Model answers cut off by max_new_tokens (or with nulls) keep what came back whole."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_items import parse_items_output  # noqa: E402
from qwen_invoice_utils import parse_json_output  # noqa: E402


class FieldsTests(unittest.TestCase):
    def test_complete_answer_is_unchanged(self) -> None:
        result = parse_json_output('```json\n{"company":"Pingo Doce","total":"12,30","nif_buyer":""}\n```')
        self.assertEqual(result["company"], "Pingo Doce")
        self.assertEqual(result["total"], "12,30")
        self.assertEqual(result["date"], "")

    def test_null_is_empty_not_none(self) -> None:
        result = parse_json_output('{"company":"Lidl","nif_buyer":null,"total":null}')
        self.assertEqual(result["nif_buyer"], "")
        self.assertEqual(result["total"], "")

    def test_truncated_answer_keeps_complete_fields(self) -> None:
        raw = ('{"company":"Continente","date":"2024-03-15","total":"45,10","nif_seller":"502011475",'
               '"iva_rows":[{"rate":"23","base":"10,00","iva":"2,30"},{"rate":"6","base":"30,00","iva":"1,80"}],'
               '"invoice_number":"FS 1/234","address":"Rua de Cima, 12, 4000-')
        result = parse_json_output(raw)
        self.assertEqual(result["company"], "Continente")
        self.assertEqual(result["total"], "45,10")
        self.assertEqual(result["nif_seller"], "502011475")
        self.assertEqual(result["invoice_number"], "FS 1/234")
        self.assertEqual(result["address"], "")  # cut off mid-value: dropped, not half kept

    def test_truncated_answer_unescapes_values(self) -> None:
        result = parse_json_output('{"company":"Caf\\u00e9 \\"Central\\"","total":"3,')
        self.assertEqual(result["company"], 'Café "Central"')
        self.assertEqual(result["total"], "")

    def test_truncated_extra_field(self) -> None:
        result = parse_json_output('{"total":"10,00","currency":"EUR","company":"X', extra_fields=("currency",))
        self.assertEqual(result["currency"], "EUR")

    def test_garbage_gives_empty_fields(self) -> None:
        self.assertTrue(all(value == "" for value in parse_json_output("não consigo ler").values()))


class ItemsTests(unittest.TestCase):
    def test_truncated_items_keep_complete_rows(self) -> None:
        raw = ('{"items":[{"descricao":"LEITE","quantidade":"2","valor":"1,58"},'
               '{"descricao":"PAO","quantidade":"1","valor":"0,40"},'
               '{"descricao":"QUEIJO FLAMENGO","quanti')
        items = parse_items_output(raw)
        self.assertEqual([item["description"] for item in items], ["LEITE", "PAO"])
        self.assertEqual(items[0]["amount"], "1,58")

    def test_truncated_before_any_row_gives_nothing(self) -> None:
        self.assertEqual(parse_items_output('{"items":[{"descri'), [])


if __name__ == "__main__":
    unittest.main()
