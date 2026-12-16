"""Shared test helpers: catalog entries from real files, and a fake GitHub."""

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import openmodels


def catalog_entry(
    path: Path, version: str, url: Optional[str] = None
) -> Dict[str, Any]:
    """A version entry built from what openmodels reports, as ``store index`` will."""
    contract = copy.deepcopy(openmodels.signature(str(path)))
    names = contract.get("inputs", {}).pop("feature_names", None)
    if names:
        try:
            contract["inputs"]["axis"] = {
                "first": float(names[0]),
                "last": float(names[-1]),
            }
        except ValueError:
            pass  # not a numeric axis: the names stay in the file only
    report = openmodels.inspect(str(path)).to_dict()
    entry: Dict[str, Any] = {
        "version": version,
        "url": url or path.name,
        "format": report["format"]["name"],
        "format_version": report["format"]["version"],
        "size": path.stat().st_size,
        "fingerprint": {
            "algorithm": "sha256",
            "value": openmodels.fingerprint(str(path)),
        },
        "signature": contract,
        "packages": report["metadata"]["packages"],
    }
    if report["verification"]:
        entry["verification"] = report["verification"]
    return entry


class FakeGitHub:
    """Serves fixed responses by URL and records every request."""

    def __init__(self) -> None:
        self.routes: Dict[str, Tuple[int, bytes, Dict[str, str]]] = {}
        self.requests: List[httpx.Request] = []
        #: URLs answered as a stream with no Content-Length.
        self.chunked: set = set()

    def add(
        self,
        url: str,
        body: bytes = b"",
        status: int = 200,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.routes[url] = (status, body, headers or {})

    def add_json(self, url: str, value: Any) -> None:
        self.add(url, json.dumps(value).encode("utf-8"))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body, headers = self.routes.get(str(request.url), (404, b"", {}))
        if str(request.url) in self.chunked:
            chunks = [body[i : i + 256] for i in range(0, len(body), 256)]
            return httpx.Response(status, content=iter(chunks), headers=headers)
        return httpx.Response(status, content=body, headers=headers)

    def client(self) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(self.handler), follow_redirects=False
        )

    def urls(self) -> List[str]:
        return [str(r.url) for r in self.requests]

    def authorized(self) -> List[str]:
        """URLs of requests that carried a token."""
        return [str(r.url) for r in self.requests if "authorization" in r.headers]
