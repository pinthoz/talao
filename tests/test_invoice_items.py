from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_items import (  # noqa: E402
    CATEGORIES,
    FALLBACK_CATEGORY,
    category_messages,
    clean_description,
    items_token_budget,
    items_total_check,
    keyword_category,
    normalize_category,
    parse_category_output,
    parse_items_output,
    receipt_category,
    section_category,
)


class LongReceiptTests(unittest.TestCase):
    def test_an_answer_cut_short_keeps_its_complete_lines(self) -> None:
        cut = '{"items":[{"descricao":"PAO","valor":"1,00"},{"descricao":"LEITE","valor":"0,8'
        self.assertEqual([item["description"] for item in parse_items_output(cut)], ["PAO"])
        cut_in_key = '{"items":[{"descricao":"PAO","valor":"1,00"},{"descricao":"OVOS","valor":"2,10"},{"desc'
        self.assertEqual(len(parse_items_output(cut_in_key)), 2)
        self.assertEqual(parse_items_output('{"items":[{"descri'), [])
        self.assertEqual(parse_items_output("nothing"), [])

    def test_budget_grows_with_the_receipt_length(self) -> None:
        self.assertEqual(items_token_budget((1000, 1000)), 1536)
        self.assertEqual(items_token_budget((1000, 2500)), 1536)
        self.assertEqual(items_token_budget((1000, 5000)), 3072)
        self.assertEqual(items_token_budget((100, 5000)), 3584)  # the ceiling
        self.assertEqual(items_token_budget((0, 10)), 3584)


class ItemParsingTests(unittest.TestCase):
    def test_parses_items_and_drops_headers_and_savings_lines(self) -> None:
        raw = (
            '```json\n{"items":[{"descricao":"(C) BOLO REI 800G","quantidade":"1","valor":"8.99"},'
            '{"descricao":"Padaria:","quantidade":"","valor":""},'
            '{"descricao":"acumula em cartao","quantidade":"1","valor":"0,36"},'
            '{"descricao":"al hum gato gourmet gold tart m 2 x 5,09","quantidade":"2","valor":"10,18"}]}\n```'
        )
        items = parse_items_output(raw)
        self.assertEqual([item["description"] for item in items],
                         ["BOLO REI 800G", "al hum gato gourmet gold tart m"])
        self.assertEqual(items[0]["amount"], "8,99")

    def test_cleans_descriptions(self) -> None:
        self.assertEqual(clean_description("al hum gato felix duo selecao 1 poupanca"),
                         "al hum gato felix duo selecao 1")
        self.assertEqual(clean_description("marмелада continente"), "marmelada continente")
        self.assertEqual(clean_description("bola mistura 80g 3 x 0,23"), "bola mistura 80g")

    def test_keeps_section_and_normalizes_quantity(self) -> None:
        raw = '{"items":[{"descricao":"LIMAO","secao":"Frutas e Legumes:","quantidade":"0,678 X 2,69","valor":"1,82"}]}'
        item = parse_items_output(raw)[0]
        self.assertEqual((item["section"], item["quantity"]), ("Frutas e Legumes", "0,678"))

    def test_invalid_output_gives_no_items(self) -> None:
        self.assertEqual(parse_items_output("não consigo ler"), [])
        self.assertEqual(parse_items_output('{"items": "x"}'), [])


class TotalCheckTests(unittest.TestCase):
    def test_sum_matches_within_a_cent(self) -> None:
        items = [{"amount": "1,19"}, {"amount": "0,70"}]
        self.assertEqual(items_total_check(items, "1,89")["matches_total"], True)
        self.assertEqual(items_total_check(items, "2,89")["matches_total"], False)

    def test_missing_amount_leaves_check_open(self) -> None:
        check = items_total_check([{"amount": "1,19"}, {"amount": ""}], "1,89")
        self.assertIsNone(check["matches_total"])
        self.assertEqual(check["missing_amounts"], 1)


class CategoryTests(unittest.TestCase):
    def test_normalizes_categories(self) -> None:
        self.assertEqual(normalize_category("Alimentacao"), "alimentação")
        self.assertEqual(normalize_category("eletronica"), "eletrónica")
        self.assertEqual(normalize_category("desconhecido"), FALLBACK_CATEGORY)

    def test_parses_one_category_per_item(self) -> None:
        self.assertEqual(parse_category_output('{"categorias":["casa","Animais"]}', 2), ["casa", "animais"])
        self.assertIsNone(parse_category_output('{"categorias":["casa"]}', 2))

    def test_keywords_decide_pet_food_and_fuel(self) -> None:
        self.assertEqual(keyword_category("AL HUM GATO JUN CNT PET LT PATE"), "animais")
        self.assertEqual(keyword_category("BARRIT CÃO FRANG/FGD"), "animais")
        self.assertEqual(keyword_category("B7-ULTIMATE DIESEL"), "transportes")
        self.assertIsNone(keyword_category("AGUA PET 1,5L"))
        self.assertIsNone(keyword_category("BOLO REI"))

    def test_sections_and_section_like_answers_map_to_categories(self) -> None:
        self.assertEqual(section_category("Frutas e Legumes"), "alimentação")
        self.assertEqual(section_category("Petfood and Care"), "animais")
        self.assertEqual(section_category("Casa-Cozinha/Lavand"), "casa")
        self.assertIsNone(section_category(""))
        self.assertEqual(normalize_category("frutas e legumes"), "alimentação")
        self.assertEqual(normalize_category("pão"), "alimentação")

    def test_receipt_category_by_value_then_by_count(self) -> None:
        items = [
            {"category": "alimentação", "amount": "2,00"},
            {"category": "animais", "amount": "8,00"},
            {"category": "alimentação", "amount": "1,00"},
        ]
        result = receipt_category(items)
        self.assertEqual((result["category"], result["basis"]), ("animais", "amount"))
        items[1]["amount"] = ""
        self.assertEqual(receipt_category(items)["category"], "alimentação")
        self.assertEqual(receipt_category(items)["basis"], "count")

    def test_category_prompt_lists_items_and_categories(self) -> None:
        text = category_messages(["BOLO REI"], "continente", ["Padaria"])[1]["content"][0]["text"]
        self.assertIn("1. BOLO REI (secção: Padaria)", text)
        self.assertIn("continente", text)
        for category in CATEGORIES:
            self.assertIn(category, text)


if __name__ == "__main__":
    unittest.main()


class FoodServiceVenueTest(unittest.TestCase):
    """In a restaurant, café or bar, food and drink are "restauração"."""

    def test_restaurant_lines_turn_groceries_into_restauracao(self):
        from invoice_items import apply_food_service

        items = [{"description": d, "category": c} for d, c in [
            ("coca-cola zero", "alimentação"), ("focaccia", "alimentação"), ("bao camarao", "alimentação"),
            ("nigiri de peixe branco trufa", "restauração"), ("gunkan ebi", "restauração"), ("saco papel", "casa")]]
        self.assertTrue(apply_food_service(items, ""))
        self.assertEqual([i["category"] for i in items],
                         ["restauração"] * 5 + ["casa"])

    def test_the_seller_name_alone_is_enough(self):
        from invoice_items import food_service_venue

        self.assertTrue(food_service_venue("Restaurante O Pátio", [{"description": "agua", "category": "alimentação"}]))
        self.assertTrue(food_service_venue("café central", []))

    def test_known_shops_never_count_as_restaurants(self):
        from invoice_items import apply_food_service

        items = [{"description": d, "category": "alimentação"} for d in ("pizza fiambre", "hamb vaca", "sopa legumes")]
        items.append({"description": "refeicao pronta", "category": "restauração"})
        items.append({"description": "salada", "category": "restauração"})
        self.assertFalse(apply_food_service(items, "continente"))
        self.assertEqual(items[0]["category"], "alimentação")

    def test_a_single_restaurant_word_is_not_enough(self):
        from invoice_items import food_service_venue

        items = [{"description": d, "category": "alimentação"} for d in ("pao", "leite", "pizza congelada", "arroz")]
        self.assertFalse(food_service_venue("", items))
