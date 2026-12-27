"""Shared test helpers: catalog entries from real files, and a fake GitHub."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import openmodels

from openmodels_hub.index import catalog_signature


def catalog_entry(
    path: Path, version: str, url: Optional[str] = None
) -> Dict[str, Any]:
    """A version entry built from what openmodels reports, as ``store index`` will."""
    contract = catalog_signature(openmodels.signature(str(path)))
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


class FakeHub(FakeGitHub):
    """A Hub where each user has the key ``omh_<username>``. Other hosts answer as in
    `FakeGitHub`."""

    def __init__(self, url: str = "https://openmodelshub.com") -> None:
        super().__init__()
        self.url = url
        self.users: Dict[str, Optional[str]] = {"omh_alice": "alice", "omh_new": None}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) in self.routes or not str(request.url).startswith(
            f"{self.url}/"
        ):
            return super().handler(request)
        self.requests.append(request)
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        if key and key not in self.users:
            return self.refuse(401, "invalid_key", "That key is wrong or was revoked.")
        if request.url.path == "/v1/me" and key:
            return httpx.Response(200, json={"username": self.users[key]})
        return self.refuse(404, "not_found", "There's no such page.")

    def refuse(self, status: int, error: str, detail: str) -> httpx.Response:
        return httpx.Response(status, json={"error": error, "detail": detail})
