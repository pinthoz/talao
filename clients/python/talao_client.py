"""A small client for the talão API (Python 3.9+, standard library only).

    from talao_client import Talao

    talao = Talao("http://127.0.0.1:8790")            # api_key="..." if TALAO_API_KEY is set
    invoice = talao.extract("fatura.jpg")             # a path, bytes or a file object
    print(invoice["fields"]["company"], invoice["values"]["total"])
    for item in invoice["items"] or []:
        print(item["description"], item["amount_value"], item["category"])

Or from the command line:

    python talao_client.py fatura.jpg [--no-items] [--url http://127.0.0.1:8790] [--api-key KEY]

Copy this one file into your project; it needs nothing else.
"""
from __future__ import annotations

import json
import mimetypes
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO, Union

ImageInput = Union[str, Path, bytes, BinaryIO]


class TalaoError(RuntimeError):
    """An error answered by the API: .code is stable (e.g. "model_server_down")."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


class Talao:
    def __init__(self, url: str = "http://127.0.0.1:8790", api_key: str | None = None, timeout: float = 300):
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout  # a long receipt with items takes 10-25 s

    def _request(self, method: str, path: str, body: bytes | None = None, content_type: str | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.url + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read())["error"]
                raise TalaoError(error.code, detail.get("code", "error"), detail.get("message", "")) from None
            except (ValueError, KeyError, TypeError):
                raise TalaoError(error.code, "http_error", str(error)) from None

    def health(self) -> dict[str, Any]:
        """{"status": "ok", "model_server": "up"|"down", "served_model": "v21", ...}"""
        return self._request("GET", "/v1/health")

    def models(self) -> dict[str, Any]:
        """{"served": "v21", "models": [{"id", "name", "note", "available", "served"}, ...]}"""
        return self._request("GET", "/v1/models")

    def extract(self, image: ImageInput, items: bool = True) -> dict[str, Any]:
        """Read one invoice. items=False skips the purchased lines (faster)."""
        if isinstance(image, (str, Path)):
            path = Path(image)
            data = path.read_bytes()
            content_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        elif isinstance(image, bytes):
            data, content_type = image, "application/octet-stream"
        else:
            data, content_type = image.read(), "application/octet-stream"
        query = "" if items else "?items=false"
        return self._request("POST", "/v1/extract" + query, data, content_type)


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Read an invoice with a running talão app.")
    parser.add_argument("image", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8790")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--no-items", action="store_true", help="Skip the purchased lines (faster).")
    args = parser.parse_args()
    invoice = Talao(args.url, args.api_key).extract(args.image, items=not args.no_items)
    print(json.dumps(invoice, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
