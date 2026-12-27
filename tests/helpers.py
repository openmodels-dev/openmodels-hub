"""Shared test helpers: catalog entries from real files, and a fake GitHub."""

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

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
        #: By owner/name: whether it's public, its license, and the file of each version.
        self.models: Dict[str, Dict[str, Any]] = {}
        #: What happens to a file on its way to whoever downloads it.
        self.damage: Callable[[bytes], bytes] = lambda file: file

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
        parts = request.url.path.split("/")
        if parts[:3] == ["", "v1", "models"] and len(parts) >= 5:
            owner, name, rest = parts[3], parts[4], parts[5:]
            mine = owner == self.users.get(key)
            if request.method == "POST" and rest == ["versions"] and mine:
                return self._push(f"{owner}/{name}", request)
            model = self.models.get(f"{owner}/{name}")
            if model and (mine or model["public"]):
                return self._read(model, rest)
        return self.refuse(404, "not_found", "There's no such model.")

    def _read(self, model: Dict[str, Any], rest: List[str]) -> httpx.Response:
        if not rest:
            return httpx.Response(200, json={"public": model["public"]})
        prints = [openmodels.fingerprint(f) for f in model["files"]]
        refs = {str(i): i for i in range(1, len(prints) + 1)}
        refs.update({f"sha256:{p}": i for i, p in enumerate(prints, 1)})
        number = {**refs, "latest": len(prints)}.get(rest[1])
        if number is None:
            return self.refuse(404, "not_found", "The model has no such version.")
        file = model["files"][number - 1]
        if rest[2:] == ["file"]:
            return httpx.Response(200, content=self.damage(file))
        answer = {
            "number": number,
            "size": len(file),
            "fingerprint": prints[number - 1],
        }
        return httpx.Response(200, json=answer)

    def _push(self, name: str, request: httpx.Request) -> httpx.Response:
        params, data = request.url.params, request.content
        settings = {
            "public": params.get("public") == "true",
            "license": params.get("license"),
        }
        model = self.models.setdefault(name, {**settings, "files": []})
        if any(k in params and model[k] != v for k, v in settings.items()):
            return self.refuse(409, "different_settings", "The model has others.")
        created = data not in model["files"]
        if created:
            model["files"].append(data)
        answer = {
            "version": model["files"].index(data) + 1,
            "public": model["public"],
            "warnings": [],
        }
        return httpx.Response(201 if created else 200, json=answer)

    def refuse(self, status: int, error: str, detail: str) -> httpx.Response:
        return httpx.Response(status, json={"error": error, "detail": detail})
