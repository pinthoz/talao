import base64
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import api_v1  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"


class ParseExtractRequestTest(unittest.TestCase):
    def test_raw_image_bytes(self):
        image, options = api_v1.parse_extract_request("/v1/extract", {"Content-Type": "image/jpeg"}, JPEG)
        self.assertEqual(image, JPEG)
        self.assertTrue(options["items"])

    def test_query_turns_items_off(self):
        _, options = api_v1.parse_extract_request("/v1/extract?items=false", {"Content-Type": "image/png"}, JPEG)
        self.assertFalse(options["items"])

    def test_multipart_form(self):
        boundary = "----talao"
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"items\"\r\n\r\n0\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"f.jpg\"\r\n"
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode() + JPEG + f"\r\n--{boundary}--\r\n".encode()
        image, options = api_v1.parse_extract_request(
            "/v1/extract", {"Content-Type": f"multipart/form-data; boundary={boundary}"}, body)
        self.assertEqual(image, JPEG)
        self.assertFalse(options["items"])

    def test_json_base64_and_data_url(self):
        for value in (base64.b64encode(JPEG).decode(), "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()):
            body = json.dumps({"image_base64": value, "items": True}).encode()
            image, options = api_v1.parse_extract_request("/v1/extract", {"Content-Type": "application/json"}, body)
            self.assertEqual(image, JPEG)
            self.assertTrue(options["items"])

    def test_missing_image_is_a_coded_error(self):
        with self.assertRaises(api_v1.RequestError) as caught:
            api_v1.parse_extract_request("/v1/extract", {"Content-Type": "application/json"}, b"{}")
        self.assertEqual(caught.exception.code, "no_image")
        self.assertEqual(caught.exception.body()["error"]["code"], "no_image")

    def test_bad_boolean(self):
        with self.assertRaises(api_v1.RequestError):
            api_v1.parse_extract_request("/v1/extract?items=maybe", {"Content-Type": "image/jpeg"}, JPEG)


class PublicResultTest(unittest.TestCase):
    RESULT = {
        "model": {"id": "v21", "name": "V21"},
        "fields": {"company": "barata & miranda lda", "nif_seller": "500321620", "total": "1.234,50",
                   "iva_amount": "11,13", "date": "2019-05-01"},
        "nif_valid": {"nif_seller": True, "nif_buyer": None},
        "items": [{"description": "Imperial", "quantity": "4", "amount": "5,40", "category": "restauração", "section": ""}],
        "items_check": {"items_sum": "5,40", "total": "1.234,50", "matches_total": False},
        "receipt_category": "restauração", "rotation": 90, "orientation": {"method": "classifier"},
        "seconds": {"orientation": 0.1, "fields": 6.8, "total": 11.6},
    }

    def test_shape_and_numbers(self):
        out = api_v1.public_result(self.RESULT)
        self.assertEqual(out["object"], "invoice")
        self.assertEqual(out["fields"]["nif_buyer"], "")  # every field is present
        self.assertEqual(out["values"], {"total": 1234.5, "iva_amount": 11.13})
        self.assertEqual(out["items"][0]["amount_value"], 5.4)
        self.assertEqual(out["items"][0]["quantity_value"], 4.0)
        self.assertIsNone(out["items"][0]["section"])
        self.assertEqual(out["checks"], {"nif_seller_valid": True, "nif_buyer_valid": None,
                                         "items_sum": 5.4, "items_match_total": False})
        self.assertEqual(out["category"], "restauração")
        self.assertEqual(out["orientation"], {"rotation_ccw": 90, "method": "classifier"})

    def test_without_items(self):
        out = api_v1.public_result({**self.RESULT, "items": None, "items_check": None, "receipt_category": None})
        self.assertIsNone(out["items"])
        self.assertIsNone(out["category"])
        self.assertIsNone(out["checks"]["items_match_total"])


class AccessTest(unittest.TestCase):
    def test_no_key_configured_allows_everyone(self):
        self.assertTrue(api_v1.authorized({}, key=""))

    def test_bearer_or_header_key(self):
        self.assertTrue(api_v1.authorized({"Authorization": "Bearer s3cret"}, key="s3cret"))
        self.assertTrue(api_v1.authorized({"X-API-Key": "s3cret"}, key="s3cret"))
        self.assertFalse(api_v1.authorized({"Authorization": "Bearer nope"}, key="s3cret"))
        self.assertFalse(api_v1.authorized({}, key="s3cret"))


if __name__ == "__main__":
    unittest.main()
