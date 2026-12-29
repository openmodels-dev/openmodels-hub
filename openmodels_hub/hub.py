"""The openmodels Hub's API, and the key that signs you in to it.

The Hub is ``https://openmodelshub.com``, or the address in ``OPENMODELS_HUB_URL``. The key comes
from ``OPENMODELS_HUB_TOKEN`` (for CI), else from what `openmodels login` saved for that address.
It's sent only there: redirects aren't followed.
"""

import json
import os
import re
import sys
import threading
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from . import config, github
from .errors import HubError, NotFoundError, TransferError
from .refs import FINGERPRINT_PATTERN

DEFAULT_URL = "https://openmodelshub.com"
URL_VARIABLE = "OPENMODELS_HUB_URL"
KEY_VARIABLE = "OPENMODELS_HUB_TOKEN"

#: An idle Hub sleeps, and takes several seconds to answer its first request.
TIMEOUT = 60.0
WAITING_AFTER = 3.0

MAX_ANSWER_BYTES = 10_000_000

#: The largest model file the Hub takes.
MAX_FILE_BYTES = 10_000_000

_KEY = re.compile(r"omh_[A-Za-z0-9_-]{1,200}")
_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})


def hub_url() -> str:
    """The Hub's address, without a slash at the end."""
    text = os.environ.get(URL_VARIABLE, "").strip() or DEFAULT_URL
    try:
        parts = urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if (
        host is None
        or parts.scheme not in ("https", "http")
        or (parts.path.strip("/") or parts.query or parts.fragment)
        or parts.username is not None
    ):
        raise HubError(f"{URL_VARIABLE} must be an address such as {DEFAULT_URL}")
    if parts.scheme == "http" and host not in _LOCAL:
        raise HubError(f"{URL_VARIABLE} must start with https://")
    name = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{name}" + (f":{port}" if port else "")


def check_key(text: str, source: str = "that") -> str:
    """The key without the spaces around it. The error never repeats what was given."""
    key = text.strip()
    if not _KEY.fullmatch(key):
        raise HubError(f"{source} isn't a Hub key: keys start with omh_")
    return key


# --- saved keys -----------------------------------------------------------------------------


def _saved_keys() -> Dict[str, str]:
    path = config.credentials_path()
    if not path.exists():
        return {}
    try:
        keys = json.loads(path.read_text(encoding="utf-8"))["keys"]
        return {str(url): str(key) for url, key in keys.items()}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HubError(
            f"{path}: unreadable; delete it and run `openmodels login`"
        ) from None


def _write_keys(keys: Dict[str, str]) -> None:
    # `write_atomic` creates the file readable only by its owner.
    text = json.dumps({"keys": keys}, indent=2) + "\n"
    config.write_atomic(config.credentials_path(), text.encode("utf-8"))


def save_key(url: str, key: str) -> None:
    _write_keys({**_saved_keys(), url: key})


def forget_key(url: str) -> bool:
    """Delete the key saved for this Hub. False if there was none."""
    keys = _saved_keys()
    if keys.pop(url, None) is None:
        return False
    if keys:
        _write_keys(keys)
    else:
        config.credentials_path().unlink()
    return True


def find_key(url: str) -> Optional[str]:
    """The key to use with this Hub, if any."""
    value = os.environ.get(KEY_VARIABLE, "").strip()
    if value:
        return check_key(value, KEY_VARIABLE)
    saved = _saved_keys().get(url)
    return check_key(saved, str(config.credentials_path())) if saved else None


# --- the API --------------------------------------------------------------------------------


class Hub:
    """The Hub's API at `url`, with `key` or as someone who isn't signed in."""

    def __init__(self, url: str, key: Optional[str] = None) -> None:
        self.url = url
        self.key = key
        self.client = github.client_factory()

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "Hub":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def name(self) -> str:
        return urlsplit(self.url).netloc

    def me(self) -> Dict[str, Any]:
        """The account the key belongs to."""
        return self._json(self._send("GET", "/v1/me")[1])

    def model(self, owner: str, name: str) -> Dict[str, Any]:
        """A model and its versions."""
        return self._json(self._send("GET", f"/v1/models/{owner}/{name}")[1])

    def version(self, owner: str, name: str, ref: str) -> Dict[str, Any]:
        """One version of a model: `ref` is its number, ``latest`` or ``sha256:<hex>``."""
        path = f"/v1/models/{owner}/{name}/versions/{ref}"
        found = self._json(self._send("GET", path)[1])
        number, size = found.get("number"), found.get("size")
        if (
            type(number) is not int
            or type(size) is not int
            or not FINGERPRINT_PATTERN.match(str(found.get("fingerprint")))
        ):
            raise TransferError(f"{self.name} sent an answer that isn't the Hub's")
        return found

    def download(self, owner: str, name: str, number: int, size: int) -> bytes:
        """The file of a version, of at most `size` bytes."""
        path = f"/v1/models/{owner}/{name}/versions/{number}/file"
        return self._send("GET", path, limit=size, waiting="Downloading...")[1]

    def push(
        self,
        owner: str,
        name: str,
        data: bytes,
        public: bool = False,
        license: Optional[str] = None,
    ) -> Tuple[bool, Dict[str, Any]]:
        """Send a model file. Returns whether it made a new version, and that version. `public`
        and `license` are for a new model: the Hub refuses them if the model has others.
        """
        params: Dict[str, str] = {}
        if public:
            params["public"] = "true"
        if license is not None:
            params["license"] = license
        status, body = self._send(
            "POST",
            f"/v1/models/{owner}/{name}/versions",
            params=params,
            content=data,
            waiting="Sending the file...",
        )
        return status == 201, self._json(body)

    def _send(
        self,
        method: str,
        path: str,
        limit: int = MAX_ANSWER_BYTES,
        params: Optional[Dict[str, str]] = None,
        content: Optional[bytes] = None,
        waiting: str = "Waiting for the Hub to wake up...",
    ) -> Tuple[int, bytes]:
        """The status and body of a successful answer, of at most `limit` bytes. Raises
        `NotFoundError` on 404, `TransferError` when the Hub can't be reached or fails, and
        `HubError` with the Hub's own explanation when it refuses."""
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        if content is not None:
            headers["Content-Type"] = "application/json"
        timer = threading.Timer(WAITING_AFTER, _say, [waiting])
        timer.daemon = True
        timer.start()
        try:
            with self.client.stream(
                method,
                self.url + path,
                params=params,
                content=content,
                headers=headers,
                timeout=TIMEOUT,
                follow_redirects=False,
            ) as response:
                timer.cancel()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise TransferError(
                            f"{self.name} sent more than the {limit} bytes allowed"
                        )
        except httpx.HTTPError as e:
            raise TransferError(f"can't reach {self.name}: {e}") from e
        finally:
            timer.cancel()
        if not response.is_success:
            raise self._refusal(response, bytes(body))
        return response.status_code, bytes(body)

    def _json(self, body: bytes) -> Dict[str, Any]:
        try:
            value = json.loads(body)
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise TransferError(f"{self.name} sent an answer that isn't the Hub's")
        return value

    def _refusal(self, response: httpx.Response, body: bytes) -> HubError:
        status = response.status_code
        if response.is_redirect:
            return TransferError(
                f"{self.name} redirects elsewhere; set {URL_VARIABLE} to the Hub's own address"
            )
        try:
            answer = json.loads(body)
            code, detail = str(answer["error"]), str(answer["detail"])
        except (ValueError, KeyError, TypeError):
            return TransferError(f"{self.name} returned HTTP {status}")
        if status >= 500:
            return TransferError(f"{self.name}: {detail}")
        if code == "invalid_key":
            fix = (
                f"check {KEY_VARIABLE}"
                if os.environ.get(KEY_VARIABLE, "").strip()
                else "run `openmodels login` with a new one"
            )
            return HubError(f"{detail.rstrip('.')}: {fix}")
        if status == 404:
            hint = ": if it's private, run `openmodels login` first"
            return NotFoundError(detail if self.key else detail.rstrip(".") + hint)
        return HubError(detail)


def _say(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()
