"""The one-file Python client: every failure is a TalaoError."""
import io
import json
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients" / "python"))

from talao_client import Talao, TalaoError  # noqa: E402


def http_error(status, body):
    return urllib.error.HTTPError("http://x/v1/extract", status, "Error", {}, io.BytesIO(body))


class ClientErrorsTest(unittest.TestCase):
    def call(self, failure):
        with mock.patch("urllib.request.urlopen", side_effect=failure):
            with self.assertRaises(TalaoError) as caught:
                Talao("http://127.0.0.1:1").extract(b"\xff\xd8")
        return caught.exception

    def test_api_errors_keep_their_code(self):
        body = json.dumps({"error": {"code": "busy", "message": "Too many readings at once."}}).encode()
        error = self.call(http_error(503, body))
        self.assertEqual((error.status, error.code, error.message), (503, "busy", "Too many readings at once."))

    def test_other_error_bodies(self):
        error = self.call(http_error(403, json.dumps({"error": "Pedido de outro site recusado."}).encode()))
        self.assertEqual((error.status, error.code, error.message), (403, "http_error", "Pedido de outro site recusado."))
        self.assertEqual(self.call(http_error(502, b"<html>bad gateway</html>")).code, "http_error")
        self.assertEqual(self.call(http_error(500, b"[1, 2]")).code, "http_error")

    def test_unreachable_and_timeouts(self):
        refused = self.call(urllib.error.URLError(ConnectionRefusedError(10061, "refused")))
        self.assertEqual((refused.status, refused.code), (0, "connection_error"))
        self.assertEqual(self.call(urllib.error.URLError(socket.timeout("timed out"))).code, "timeout")
        self.assertEqual(self.call(TimeoutError()).code, "timeout")
        self.assertEqual(self.call(ConnectionResetError()).code, "connection_error")


if __name__ == "__main__":
    unittest.main()
