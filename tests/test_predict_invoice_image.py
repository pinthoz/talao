"""predict_invoice_image end to end with a scripted model: the re-read decisions.

The fake model answers by prompt (the main reading, the seller, buyer and
role tax ID prompts, the company prompt) and records every call, so each
test checks both the result and how many model passes it cost.
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from typing import Any

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_company import CompanyLexicon, company_prompt  # noqa: E402
from invoice_nif_fallback import NIF_BUYER_PROMPT, NIF_ROLES_PROMPT, NIF_SELLER_PROMPT  # noqa: E402
from llama_server_client import HF_IMAGE_PLACEHOLDER, LlamaServerModel  # noqa: E402
from predict_qwen3_vl import predict_invoice_image, recover_company, recover_nif_roles  # noqa: E402

PROMPTS = {
    NIF_SELLER_PROMPT: "seller",
    NIF_BUYER_PROMPT: "buyer",
    NIF_ROLES_PROMPT: "roles",
    company_prompt(): "company",
}


class FakeProcessor:
    """Renders a prompt that names the task (the user text) around the image placeholder."""

    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=True):
        text = messages[-1]["content"][-1]["text"]
        image = HF_IMAGE_PLACEHOLDER if any(part.get("type") == "image" for part in messages[-1]["content"]) else ""
        return f"{image}{text}"


class FakeModel(LlamaServerModel):
    """Answers each task from a list (one answer per call, the last one repeating)."""

    def __init__(self, answers: dict[str, Any]):
        super().__init__("http://fake", props={"media_marker": "<m>", "total_slots": 4})
        self.answers = {task: list(value) if isinstance(value, list) else [value] for task, value in answers.items()}
        self.calls: list[tuple[str, tuple[int, int]]] = []
        self._calls_lock = threading.Lock()

    def task(self, prompt: str) -> str:
        text = prompt.replace(HF_IMAGE_PLACEHOLDER, "")
        return PROMPTS.get(text, "main")

    def generate(self, processor, prompt, image, max_new_tokens, **kwargs):
        task = self.task(prompt)
        with self._calls_lock:
            self.calls.append((task, image.size))
            queue = self.answers.get(task) or ["{}"]
            answer = queue.pop(0) if len(queue) > 1 else queue[0]
        return answer if isinstance(answer, str) else json.dumps(answer)

    def count(self, task: str) -> int:
        return sum(1 for name, _ in self.calls if name == task)


def main_answer(**fields: Any) -> dict[str, Any]:
    answer = {"company": "loja nova", "nif_seller": "515687316", "nif_buyer": "", "invoice_number": "FT 1/2",
              "date": "2024-05-01", "total": "12,30", "iva_amount": "2,30", "iva_rows": [], "address": "rua"}
    answer.update(fields)
    return answer


def predict(model: FakeModel, lexicon: CompanyLexicon | None = None, registry: dict | None = None) -> dict[str, Any]:
    """The engine's configuration (app/engine.py read_fields)."""
    return predict_invoice_image(
        model, FakeProcessor(), Image.new("RGB", (400, 800), "white"),
        max_new_tokens=256, total_fallback=False, iva_fallback=False, iva_single_pass=True,
        nif_fallback=True, nif_single_valid=True, seller_header_fallback=False,
        invoice_fallback=False, company_fallback=True, company_fallback_policy="conservative",
        fallback_batch_size=2, postprocess=False, prompt_version="v3", image_focus="receipt",
        hybrid_profile="manual", iva_fallback_policy="invalid",
        company_registry=registry if registry is not None else {},
        company_lexicon=lexicon or CompanyLexicon(companies=(), aliases={}),
    )


class NifRereadTests(unittest.TestCase):
    def test_consumer_final_buyer_costs_no_reread(self) -> None:
        for placeholder in ("Consumidor Final", "999999990", "NIF: CONSUMIDOR FINAL"):
            with self.subTest(placeholder=placeholder):
                model = FakeModel({"main": main_answer(nif_buyer=placeholder)})
                result = predict(model)
                self.assertEqual(result["prediction"]["nif_buyer"], "")
                self.assertEqual(result["nif_fallback"]["buyer_placeholder_cleared"], placeholder)
                self.assertFalse(result["nif_fallback"]["triggered"])
                self.assertEqual(len(model.calls), 1)

    def test_invalid_buyer_takes_the_single_valid_reread(self) -> None:
        model = FakeModel({
            "main": main_answer(nif_buyer="152455257"),
            "buyer": [{"nif_buyer": "152455256", "buyer_evidence": "Cliente"},
                      {"nif_buyer": "", "buyer_evidence": ""}],
        })
        result = predict(model)
        self.assertEqual(result["prediction"]["nif_buyer"], "152455256")
        self.assertTrue(result["nif_fallback"]["single_valid"]["buyer"])
        self.assertEqual(model.count("seller"), 0)

    def test_invalid_buyer_read_as_consumer_final_is_cleared(self) -> None:
        model = FakeModel({
            "main": main_answer(nif_buyer="12345"),
            "buyer": {"nif_buyer": "", "buyer_evidence": "Consumidor Final"},
        })
        result = predict(model)
        self.assertEqual(result["prediction"]["nif_buyer"], "")
        self.assertEqual(result["nif_fallback"]["changes"]["nif_buyer"]["reason"], "consumer_final_consensus")
        self.assertEqual(model.count("buyer"), 2)  # the first two crops agree: no second batch

    def test_role_swap_moves_the_buyer_to_the_seller(self) -> None:
        model = FakeModel({
            "main": main_answer(nif_seller="", nif_buyer="502790024"),
            "roles": {"nif_seller": "502790024", "seller_evidence": "NIPC", "nif_buyer": "", "buyer_evidence": ""},
        })
        result = predict(model)
        self.assertEqual((result["prediction"]["nif_seller"], result["prediction"]["nif_buyer"]), ("502790024", ""))
        self.assertEqual(model.count("roles"), 1)

    def test_duplicate_pair_needs_both_roles(self) -> None:
        answers = {
            "main": main_answer(nif_buyer="515687316"),
            "seller": {"nif_seller": "515687316", "seller_evidence": "NIF"},
            "buyer": {"nif_buyer": "502790024", "buyer_evidence": "Cliente"},
        }
        result = predict(FakeModel(answers))
        self.assertEqual((result["prediction"]["nif_seller"], result["prediction"]["nif_buyer"]),
                         ("515687316", "502790024"))
        # Only one role agreeing is not a safe pair: nothing changes.
        answers["buyer"] = {"nif_buyer": "", "buyer_evidence": ""}
        unsafe = predict(FakeModel(answers))
        self.assertEqual(unsafe["prediction"]["nif_buyer"], "515687316")
        self.assertFalse(unsafe["nif_fallback"]["applied"])

    def test_valid_pair_is_read_once(self) -> None:
        model = FakeModel({"main": main_answer(nif_buyer="502790024")})
        result = predict(model)
        self.assertEqual(result["prediction"]["nif_buyer"], "502790024")
        self.assertEqual(len(model.calls), 1)


class CompanyConflictTests(unittest.TestCase):
    def test_a_name_inside_a_shop_name_is_no_seller_conflict(self) -> None:
        # "amelia" (514355719) is in the lexicon and the registry; "Farmácia
        # Amélia" with another NIF is another shop, not a misread seller.
        from invoice_company import load_deployment_company_lexicon
        from invoice_postprocessing import load_company_registry

        model = FakeModel({"main": main_answer(company="Farmácia Amélia", nif_seller="152455256")})
        result = predict(model, load_deployment_company_lexicon(), load_company_registry())
        self.assertEqual(result["nif_fallback"]["reasons"], [])
        self.assertEqual(len(model.calls), 1)
        conflict = FakeModel({
            "main": main_answer(company="Amélia", nif_seller="152455256"),
            "seller": {"nif_seller": "514355719", "seller_evidence": "NIF"},
        })
        result = predict(conflict, load_deployment_company_lexicon(), load_company_registry())
        self.assertIn("seller_company_conflict", result["nif_fallback"]["reasons"])
        self.assertEqual(result["prediction"]["nif_seller"], "514355719")


class RecoveryTests(unittest.TestCase):
    def test_recover_nif_roles_needs_agreement_or_a_single_valid_reading(self) -> None:
        image = Image.new("RGB", (100, 200))
        agreeing = FakeModel({"seller": {"nif_seller": "515687316", "seller_evidence": "NIF"}})
        result = recover_nif_roles(agreeing, FakeProcessor(), image, 96, 2, roles=("seller",))
        self.assertEqual(result["selected"]["seller"], "515687316")
        self.assertEqual(result["agreement"]["seller"], 2)
        lone = FakeModel({"buyer": [{"nif_buyer": "152455256"}, {"nif_buyer": ""}]})
        strict = recover_nif_roles(lone, FakeProcessor(), image, 96, 2, roles=("buyer",))
        self.assertEqual(strict["selected"]["buyer"], "")
        self.assertEqual(lone.count("buyer"), 4)  # both batches, no agreement
        lone = FakeModel({"buyer": [{"nif_buyer": "152455256"}, {"nif_buyer": ""}]})
        single = recover_nif_roles(lone, FakeProcessor(), image, 96, 2, roles=("buyer",), single_valid_roles=("buyer",))
        self.assertEqual(single["selected"]["buyer"], "152455256")
        self.assertTrue(single["single_valid"]["buyer"])
        # The other party's number is never taken.
        lone = FakeModel({"buyer": [{"nif_buyer": "152455256"}, {"nif_buyer": ""}]})
        excluded = recover_nif_roles(lone, FakeProcessor(), image, 96, 2, roles=("buyer",),
                                     single_valid_roles=("buyer",), exclude={"buyer": "152455256"})
        self.assertEqual(excluded["selected"]["buyer"], "")

    def test_recover_company_stops_at_the_first_agreeing_batch(self) -> None:
        lexicon = CompanyLexicon(companies=("pingo doce",), aliases={})
        image = Image.new("RGB", (100, 200))
        model = FakeModel({"company": ['{"company":"Pingo Doce"}', '{"company":"pingo doce"}', '{"company":"x"}']})
        selected, audit = recover_company(model, FakeProcessor(), image, lexicon, 64, 2, 2)
        self.assertEqual(selected, "pingo doce")
        self.assertEqual(model.count("company"), 2)
        self.assertEqual(audit["agreement"], 2)
        split = FakeModel({"company": ['{"company":"a"}', '{"company":"b"}', '{"company":"c"}']})
        selected, audit = recover_company(split, FakeProcessor(), image, lexicon, 64, 2, 2)
        self.assertIsNone(selected)
        self.assertEqual(split.count("company"), 3)


class IvaSinglePassTests(unittest.TestCase):
    def test_gross_read_as_base_keeps_the_printed_vat(self) -> None:
        rows = [{"rate": "23", "base": "12,30", "iva": "2,30"}]
        result = predict(FakeModel({"main": main_answer(iva_amount="2,30", iva_rows=rows)}))
        self.assertEqual(result["prediction"]["iva_amount"], "2,30")

    def test_rows_complete_a_missing_vat(self) -> None:
        rows = [{"rate": "6", "base": "10,00", "iva": "0,60"}, {"rate": "0", "base": "3,00", "iva": ""}]
        result = predict(FakeModel({"main": main_answer(iva_amount="", iva_rows=rows)}))
        self.assertEqual(result["prediction"]["iva_amount"], "0,60")


if __name__ == "__main__":
    unittest.main()
