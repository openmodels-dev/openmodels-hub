"""Model and store references.

A reference names its source:

- ``owner/name`` is a model on the openmodels Hub;
- ``github.com/acme/spectra-models/soil-oc`` is a model in a store, addressed by host and
  repository. The last segment is the model; everything between the host and it is the
  repository;
- ``gh:acme/spectra-models/soil-oc`` is the same, written with a host shortcut.

Any of them can end with a selector: ``:tag``, ``@version`` or ``@sha256:<hex>`` (a
fingerprint pin). With none, the ``latest`` tag is used.
"""

import re
from dataclasses import dataclass
from typing import Optional, Tuple

from .errors import RefError

#: Host shortcuts, input only: the full form is what gets written and printed.
HOST_SHORTCUTS = {"gh": "github.com"}

#: Shortcuts kept for hosts that aren't supported yet.
RESERVED_SHORTCUTS = {"gl": "gitlab.com"}

#: Hosts whose stores the client can read.
SUPPORTED_HOSTS = frozenset({"github.com"})

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
VERSION_PATTERN = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}$")
FINGERPRINT_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]+$")
_HOST = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


@dataclass(frozen=True)
class Selector:
    """Which version of a model: by tag, by version label or by fingerprint. ``kind`` None
    means the ``latest`` tag."""

    kind: Optional[str] = None  # "tag", "version", "fingerprint" or None
    value: Optional[str] = None

    def __str__(self) -> str:
        if self.kind == "tag":
            return f":{self.value}"
        if self.kind == "version":
            return f"@{self.value}"
        if self.kind == "fingerprint":
            return f"@sha256:{self.value}"
        return ""


@dataclass(frozen=True)
class StoreLocation:
    """A store: a host and the repository path on it."""

    host: str
    repo: Tuple[str, ...]

    @property
    def full(self) -> str:
        """The full form, as stored and printed: ``github.com/acme/spectra-models``."""
        return "/".join((self.host, *self.repo))

    def __str__(self) -> str:
        return self.full


@dataclass(frozen=True)
class ModelRef:
    """A model reference. ``store`` is None for a Hub model, whose namespace is ``owner``."""

    model: str
    selector: Selector
    store: Optional[StoreLocation] = None
    owner: Optional[str] = None

    @property
    def is_hub(self) -> bool:
        return self.store is None

    def __str__(self) -> str:
        base = (
            f"{self.store.full}/{self.model}"
            if self.store
            else f"{self.owner}/{self.model}"
        )
        return base + str(self.selector)


def _expand_shortcut(text: str) -> Tuple[str, bool]:
    """``gh:rest`` -> ``github.com/rest``. Returns the text and whether it named a host."""
    prefix, sep, rest = text.partition(":")
    if not sep or "/" in prefix:
        return text, False
    if prefix in HOST_SHORTCUTS:
        return f"{HOST_SHORTCUTS[prefix]}/{rest}", True
    if prefix in RESERVED_SHORTCUTS:
        raise RefError(
            f"{text!r}: {RESERVED_SHORTCUTS[prefix]} stores aren't supported yet"
        )
    if "." in prefix or "/" not in rest:
        # A tag on a bare model name (`soil-oc:latest`), not a shortcut.
        return text, False
    known = ", ".join(f"{k}:" for k in HOST_SHORTCUTS)
    raise RefError(f"{text!r}: unknown host shortcut {prefix + ':'!r} (known: {known})")


def _split_selector(text: str) -> Tuple[str, Selector]:
    """Split ``path/name:tag``, ``path/name@version`` or ``path/name@sha256:<hex>``."""
    head, slash, last = text.rpartition("/")
    if "@" in last:
        name, _, value = last.partition("@")
        if value.startswith("sha256:"):
            digest = value[len("sha256:") :]
            if not FINGERPRINT_PATTERN.match(digest):
                raise RefError(
                    f"{text!r}: a fingerprint pin is @sha256: and 64 lowercase hex digits"
                )
            selector = Selector("fingerprint", digest)
        else:
            if not VERSION_PATTERN.match(value):
                raise RefError(f"{text!r}: {value!r} isn't a valid version")
            selector = Selector("version", value)
    elif ":" in last:
        name, _, value = last.partition(":")
        if not NAME_PATTERN.match(value):
            raise RefError(f"{text!r}: {value!r} isn't a valid tag")
        selector = Selector("tag", value)
    else:
        name, selector = last, Selector()
    return head + slash + name, selector


def _check_model_name(name: str, text: str) -> None:
    if not NAME_PATTERN.match(name):
        raise RefError(
            f"{text!r}: {name!r} isn't a valid model name (lowercase letters, digits, "
            "'.', '_' and '-')"
        )


def parse_store(text: str) -> StoreLocation:
    """A store location: ``gh:acme/spectra-models``, ``github.com/acme/spectra-models`` or
    ``https://github.com/acme/spectra-models(.git)``."""
    original = text
    text = text.strip()
    if text.startswith("https://"):
        text = text[len("https://") :]
    elif "://" in text:
        raise RefError(f"{original!r}: only https URLs name a store")
    text, _ = _expand_shortcut(text)
    text = text.rstrip("/")
    if text.endswith(".git"):
        text = text[: -len(".git")]
    host, _, path = text.partition("/")
    if not _HOST.match(host):
        raise RefError(
            f"{original!r}: name a store by host and repository, such as "
            "gh:owner/repo or github.com/owner/repo"
        )
    repo = tuple(path.split("/")) if path else ()
    return _location(host, repo, original)


def _location(host: str, repo: Tuple[str, ...], text: str) -> StoreLocation:
    if not repo or not all(_SEGMENT.match(s) and s not in (".", "..") for s in repo):
        raise RefError(f"{text!r}: missing or invalid repository path")
    if host == "github.com" and len(repo) != 2:
        raise RefError(f"{text!r}: a GitHub store is github.com/<owner>/<repo>")
    return StoreLocation(host, repo)


def parse_ref(text: str) -> ModelRef:
    """Parse a model reference (see the module docstring)."""
    original = text
    text = text.strip()
    if not text:
        raise RefError("empty model reference")
    text, shortcut = _expand_shortcut(text)
    path, selector = _split_selector(text)
    segments = path.split("/")
    if shortcut or "." in segments[0]:
        host, *rest = segments
        if not _HOST.match(host):
            raise RefError(f"{original!r}: {host!r} isn't a host name")
        if len(rest) < 2:
            raise RefError(
                f"{original!r}: a store model is <host>/<repository>/<model>, such as "
                "gh:acme/spectra-models/soil-oc"
            )
        *repo, model = rest
        _check_model_name(model, original)
        return ModelRef(model, selector, store=_location(host, tuple(repo), original))
    if len(segments) != 2:
        raise RefError(
            f"{original!r}: a Hub model is <owner>/<name>; a store model starts with its "
            "host (gh:owner/repo/model); or pass --store ALIAS with the model name"
        )
    owner, model = segments
    if not NAME_PATTERN.match(owner):
        raise RefError(f"{original!r}: {owner!r} isn't a valid owner name")
    _check_model_name(model, original)
    return ModelRef(model, selector, owner=owner)


def parse_model_name(text: str) -> Tuple[str, Selector]:
    """A bare model name with an optional selector, for ``--store``: ``soil-oc:latest``."""
    if "/" in text:
        raise RefError(f"{text!r}: with --store, give only the model name and selector")
    name, selector = _split_selector(text.strip())
    _check_model_name(name, text)
    return name, selector
