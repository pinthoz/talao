from decimal import Decimal
from pathlib import Path
import sys
import unittest

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_iva_fallback import (
    IvaCandidate,
    iva_crops,
    iva_fast_crop,
    normalize_iva_component,
    normalize_iva_rate,
    parse_iva_components,
    parse_iva_rows_value,
    select_iva_candidate,
    sum_iva_components,
)


class IvaFallbackTests(unittest.TestCase):
    def test_parse_and_sum_multiple_iva_rows(self) -> None:
        components = parse_iva_components('{"iva_components":["8,23","1.68"]}')
        self.assertEqual(components, ("8,23", "1,68"))
        self.assertEqual(sum_iva_components(components), "9,91")

    def test_parse_rejects_non_list_or_invalid_amount(self) -> None:
        self.assertEqual(parse_iva_components('{"iva_components":"8,23"}'), ())
        self.assertEqual(parse_iva_components('{"iva_components":["13%"]}'), ())

    def test_zero_rows_are_ignored_but_not_a_valid_total(self) -> None:
        self.assertEqual(
            parse_iva_components('{"iva_components":["0,00","0,61"]}'),
            ("0,61",),
        )
        self.assertIsNone(sum_iva_components(()))
        self.assertEqual(normalize_iva_component("0"), Decimal("0.00"))

    def test_structured_rows_are_validated_and_summed(self) -> None:
        text = (
            '{"iva_rows":['
            '{"rate":"13,00","base":"63,27","iva":"8,23"},'
            '{"rate":"23,00","base":"7,32","iva":"1,68"}]}'
        )
        components = parse_iva_components(text)
        self.assertEqual(components, ("8,23", "1,68"))
        self.assertEqual(sum_iva_components(components), "9,91")

    def test_three_mainland_rates_are_summed(self) -> None:
        text = (
            '{"iva_rows":['
            '{"rate":"6,00","base":"10,14","iva":"0,61"},'
            '{"rate":"13,00","base":"4,02","iva":"0,52"},'
            '{"rate":"23,00","base":"0,81","iva":"0,19"}]}'
        )
        components = parse_iva_components(text)
        self.assertEqual(components, ("0,61", "0,52", "0,19"))
        self.assertEqual(sum_iva_components(components), "1,32")

    def test_percent_suffix_in_rates_keeps_all_three_rows(self) -> None:
        text = (
            '{"iva_amount":"1,04","iva_rows":['
            '{"rate":"13%","base":"7,96","iva":"1,04"},'
            '{"rate":"6%","base":"1,51","iva":"0,09"},'
            '{"rate":"23%","base":"2,28","iva":"0,52"}]}'
        )
        components = parse_iva_components(text, require_rows=True)
        self.assertEqual(components, ("1,04", "0,09", "0,52"))
        self.assertEqual(sum_iva_components(components), "1,65")
        self.assertEqual(normalize_iva_rate("13 %"), Decimal("13.00"))
        self.assertIsNone(normalize_iva_component("13%"))

    def test_percent_suffix_does_not_relax_other_columns(self) -> None:
        self.assertEqual(
            parse_iva_rows_value(
                [{"rate": "21%", "base": "10,00", "iva": "2,10"}]
            ),
            (),
        )
        self.assertEqual(
            parse_iva_rows_value(
                [{"rate": "13%", "base": "7,96%", "iva": "1,04"}],
                require_rate_base=True,
            ),
            (),
        )

    def test_rejects_more_than_three_rows_or_non_mainland_rate(self) -> None:
        self.assertEqual(
            parse_iva_components('{"iva_components":["1","2","3","4"]}'), ()
        )
        self.assertEqual(
            parse_iva_rows_value(
                [{"rate": "21,00", "base": "10,00", "iva": "2,10"}]
            ),
            (),
        )

    def test_printed_iva_wins_over_base_times_rate(self) -> None:
        # base x rate is only a stand-in for a missing VAT: a printed amount
        # that disagrees may be the right one (the base may be misread).
        rows = parse_iva_rows_value(
            [{"rate": "23,00", "base": "47,97", "iva": "4,79"}]
        )
        self.assertEqual(tuple(row.iva for row in rows), ("4,79",))

    def test_gross_value_read_as_base_keeps_the_printed_iva(self) -> None:
        # 12,30 is the value with VAT: 2,30 = 12,30 x 23 / 123, not 12,30 x 23%.
        rows = parse_iva_rows_value([{"rate": "23", "base": "12,30", "iva": "2,30"}])
        self.assertEqual(tuple(row.iva for row in rows), ("2,30",))
        self.assertEqual(
            parse_iva_components('{"iva_rows":[{"rate":"23","base":"12,30","iva":"2,30"}]}', require_rows=True),
            ("2,30",),
        )

    def test_base_times_rate_only_when_iva_is_missing_or_impossible(self) -> None:
        rows = parse_iva_rows_value([
            {"rate": "23,00", "base": "10,00", "iva": ""},      # missing
            {"rate": "13,00", "base": "10,00", "iva": "11,30"},  # the gross in the VAT column
            {"rate": "6,00", "base": "10,00", "iva": "0"},       # zero for a taxed row
        ])
        self.assertEqual(tuple(row.iva for row in rows), ("2,30", "1,30", "0,60"))

    def test_exempt_and_regional_rates_are_accepted(self) -> None:
        exempt = parse_iva_rows_value([
            {"rate": "0%", "base": "5,00", "iva": ""},
            {"rate": "23%", "base": "10,00", "iva": "2,30"},
        ])
        self.assertEqual(tuple((row.rate, row.iva) for row in exempt), (("0,00", "0,00"), ("23,00", "2,30")))
        self.assertEqual(sum_iva_components(row.iva for row in exempt), "2,30")
        madeira = parse_iva_rows_value([
            {"rate": "4", "base": "10,00", "iva": "0,40"},
            {"rate": "12", "base": "10,00", "iva": "1,20"},
            {"rate": "22", "base": "10,00", "iva": "2,20"},
        ])
        self.assertEqual(len(madeira), 3)
        azores = parse_iva_rows_value([
            {"rate": "9", "base": "10,00", "iva": "0,90"},
            {"rate": "16", "base": "10,00", "iva": "1,60"},
        ])
        self.assertEqual(tuple(row.iva for row in azores), ("0,90", "1,60"))
        # Four rows: three rates and the exempt one.
        four = parse_iva_rows_value([
            {"rate": "0", "base": "1,00", "iva": ""},
            {"rate": "6", "base": "10,00", "iva": "0,60"},
            {"rate": "13", "base": "10,00", "iva": "1,30"},
            {"rate": "23", "base": "10,00", "iva": "2,30"},
        ])
        self.assertEqual(len(four), 4)

    def test_only_exempt_rows_are_no_vat_total(self) -> None:
        components = parse_iva_components('{"iva_rows":[{"rate":"0","base":"5,00","iva":"0,00"}]}', require_rows=True)
        self.assertEqual(components, ("0,00",))
        self.assertIsNone(sum_iva_components(components))

    def test_components_accept_thousands_but_not_signs_or_three_decimals(self) -> None:
        self.assertEqual(normalize_iva_component("1.234,56"), Decimal("1234.56"))
        self.assertEqual(normalize_iva_component("1,234.56"), Decimal("1234.56"))
        self.assertIsNone(normalize_iva_component("-2,30"))
        self.assertEqual(normalize_iva_component("-2,30", allow_negative=True), Decimal("-2.30"))
        self.assertIsNone(normalize_iva_component("8,235"))

    def test_fast_mode_requires_structured_rows(self) -> None:
        self.assertEqual(
            parse_iva_components(
                '{"iva_components":["0,81"]}', require_rows=True
            ),
            (),
        )

    def test_fast_mode_recovers_truncated_third_row(self) -> None:
        truncated = (
            '{"iva_rows":['
            '{"rate":"6,00","base":"10,14","iva":"0,61"},'
            '{"rate":"13,00","base":"4,02","iva":"0,52"},'
            '{"rate":"23,00","base":"0,81","iva'
        )
        components = parse_iva_components(truncated, require_rows=True)
        self.assertEqual(components, ("0,61", "0,52", "0,19"))
        self.assertEqual(sum_iva_components(components), "1,32")
        self.assertEqual(
            parse_iva_components(
                '{"iva_rows":[{"rate":"","base":"","iva":"0,81"}]}',
                require_rows=True,
            ),
            (),
        )

    def test_accepts_explicit_iva_without_rate_or_base(self) -> None:
        rows = parse_iva_rows_value(
            [{"rate": "", "base": "", "iva": "13,72"}]
        )
        self.assertEqual(tuple(row.iva for row in rows), ("13,72",))

    def test_consensus_selects_python_summed_total(self) -> None:
        candidates = [
            IvaCandidate("full", "", ("0,61", "0,52", "0,19"), "1,32"),
            IvaCandidate("middle", "", ("0,61", "0,52", "0,19"), "1,32"),
            IvaCandidate("lower", "", ("0,61",), "0,61"),
        ]
        self.assertEqual(select_iva_candidate(candidates, 2), ("1,32", 2))

    def test_iva_crops_have_expected_names(self) -> None:
        crops = iva_crops(Image.new("RGB", (100, 200)))
        self.assertEqual(tuple(crops), ("full", "middle", "middle_lower", "lower"))
        self.assertEqual(crops["middle"].size, (100, 106))
        self.assertEqual(iva_fast_crop(Image.new("RGB", (100, 200))).size, (100, 74))


if __name__ == "__main__":
    unittest.main()
