"""Reading stores on GitHub.

Without a token, files come from ``raw.githubusercontent.com`` and release assets from their
download URL: public stores only. With a token (``GITHUB_TOKEN``, ``GH_TOKEN`` or the ``gh``
command's login), everything in the store's repository goes through the GitHub API, which also
serves private repositories:

- the catalog and files in the repository: the contents API, raw media type;
- release assets (``https://github.com/<owner>/<repo>/releases/download/<tag>/<file>``): the
  release's asset, with ``Accept: application/octet-stream``.

The token is sent only to ``api.github.com``, never to another host, and never after a
redirect: an asset download redirects to a signed URL that needs no token.
"""

import json
import os
import re
import shutil
import subprocess
from typing import Callable, Dict, Optional
from urllib.parse import quote, urljoin, urlsplit

import httpx

from .catalog import CATALOG_FILE, MAX_CATALOG_BYTES
from .errors import NotFoundError, TransferError
from .refs import StoreLocation

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

#: The only host the token is ever sent to.
TOKEN_HOSTS = frozenset({"api.github.com"})

_MAX_REDIRECTS = 5
_RELEASE_ASSET = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/?#]+)$"
)


def _default_client() -> httpx.Client:
    from . import __version__

    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=10.0),
        headers={"User-Agent": f"openmodels-hub/{__version__}"},
        follow_redirects=False,
    )


#: Builds the HTTP client; tests replace it with one on a mock transport.
client_factory: Callable[[], httpx.Client] = _default_client


def github_token() -> Optional[str]:
    """A GitHub token from ``GITHUB_TOKEN``, ``GH_TOKEN``, else ``gh auth token``."""
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    gh = shutil.which("gh")
    if gh is None:
        return None
    try:
        out = subprocess.run(
            [gh, "auth", "token", "--hostname", "github.com"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    token = out.stdout.strip()
    return token if out.returncode == 0 and token else None


class Fetcher:
    """GET with a size limit, manual redirects and the token rule above."""

    def __init__(self, client: httpx.Client, token: Optional[str] = None) -> None:
        self.client = client
        self.token = token

    def get(
        self,
        url: str,
        limit: int,
        accept: Optional[str] = None,
        authenticate: bool = False,
        what: str = "file",
    ) -> bytes:
        """The body of `url`, at most `limit` bytes. Raises `NotFoundError` on 404 (and on
        401/403 with a hint about the token), `TransferError` on anything else."""
        current = url
        send_token = authenticate
        for _ in range(_MAX_REDIRECTS + 1):
            parts = urlsplit(current)
            if parts.scheme != "https":
                raise TransferError(f"{what}: refusing non-https URL {current}")
            headers: Dict[str, str] = {}
            if accept:
                headers["Accept"] = accept
            if send_token and self.token and parts.hostname in TOKEN_HOSTS:
                headers["Authorization"] = f"Bearer {self.token}"
                headers["X-GitHub-Api-Version"] = "2022-11-28"
            try:
                with self.client.stream("GET", current, headers=headers) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise TransferError(f"{what}: redirect without a location")
                        current = urljoin(current, location)
                        send_token = False  # never past a redirect
                        continue
                    if response.status_code in (401, 403, 404):
                        raise NotFoundError(
                            f"{what}: {url} returned {response.status_code}"
                            + _access_hint(self.token, response.status_code)
                        )
                    if response.status_code != 200:
                        raise TransferError(
                            f"{what}: {url} returned HTTP {response.status_code}"
                        )
                    declared = response.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > limit:
                        raise TransferError(
                            f"{what}: {url} is {declared} bytes, more than the "
                            f"{limit} allowed"
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > limit:
                            raise TransferError(
                                f"{what}: {url} sent more than the {limit} bytes allowed"
                            )
                    return bytes(body)
            except httpx.HTTPError as e:
                raise TransferError(f"{what}: {url}: {e}") from e
        raise TransferError(f"{what}: {url}: too many redirects")


def _access_hint(token: Optional[str], status: int) -> str:
    if token is None:
        return " (for a private store, set GITHUB_TOKEN or log in with `gh auth login`)"
    if status in (401, 403):
        return (
            " (check that the token can read this repository, and that it's authorized "
            "for the organization if it uses SSO)"
        )
    return ""


class GitHubStore:
    """A store in a GitHub repository, read at `ref` (a branch, tag or commit; default the
    repository's default branch)."""

    def __init__(
        self, location: StoreLocation, fetcher: Fetcher, ref: Optional[str] = None
    ) -> None:
        if location.host != "github.com":
            raise TransferError(f"{location}: not a GitHub store")
        self.location = location
        self.owner, self.repo = location.repo
        self.fetcher = fetcher
        self.ref = ref

    def _api_contents(self, path: str) -> str:
        url = f"{API}/repos/{self.owner}/{self.repo}/contents/{quote(path)}"
        return url + (f"?ref={quote(self.ref, safe='')}" if self.ref else "")

    def _raw(self, path: str) -> str:
        ref = quote(self.ref or "HEAD", safe="")
        return f"{RAW}/{self.owner}/{self.repo}/{ref}/{quote(path)}"

    def _repo_file(self, path: str, limit: int, what: str) -> bytes:
        if self.fetcher.token:
            try:
                return self.fetcher.get(
                    self._api_contents(path),
                    limit,
                    accept="application/vnd.github.raw+json",
                    authenticate=True,
                    what=what,
                )
            except NotFoundError:
                # A public repository the token can't see (another org's SSO, a
                # fine-grained token for other repos) still reads without it.
                pass
        return self.fetcher.get(self._raw(path), limit, what=what)

    def catalog(self) -> bytes:
        return self._repo_file(
            CATALOG_FILE, MAX_CATALOG_BYTES, f"{self.location} catalog"
        )

    def file(self, url: str, limit: int) -> bytes:
        """A model file named by a catalog `url`: relative to the catalog, or absolute."""
        if not url.startswith("https://"):
            return self._repo_file(url, limit, url)
        match = _RELEASE_ASSET.match(url)
        if match and self.fetcher.token:
            owner, repo, tag, name = match.groups()
            try:
                return self._release_asset(owner, repo, tag, name, limit)
            except NotFoundError:
                pass
        return self.fetcher.get(url, limit, what=url)

    def _release_asset(
        self, owner: str, repo: str, tag: str, name: str, limit: int
    ) -> bytes:
        release_url = f"{API}/repos/{owner}/{repo}/releases/tags/{tag}"
        release = json.loads(
            self.fetcher.get(
                release_url,
                4 * 1024 * 1024,
                accept="application/vnd.github+json",
                authenticate=True,
                what=f"release {tag}",
            )
        )
        for asset in release.get("assets", []):
            if asset.get("name") == name and isinstance(asset.get("url"), str):
                asset_url = asset["url"]
                if urlsplit(asset_url).hostname not in TOKEN_HOSTS:
                    break
                return self.fetcher.get(
                    asset_url,
                    limit,
                    accept="application/octet-stream",
                    authenticate=True,
                    what=name,
                )
        raise NotFoundError(f"release {tag} of {owner}/{repo} has no asset {name!r}")
