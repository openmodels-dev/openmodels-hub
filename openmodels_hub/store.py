"""Stores: adding them, reading their catalogs, and getting model files safely.

A file from a store is untrusted until checked. `Stores.fetch` checks, in order:

1. the download stops past the size in the catalog (and a global cap);
2. its size is exactly the catalog's;
3. ``openmodels.inspect`` reads it without building anything: the fingerprint it computes
   must be the catalog's, the file's own stored fingerprint must match, and it must report
   no problems (pickle refused, unknown classes, refused functions);
4. only then is it cached, by fingerprint.

Loading the model (`load_model`) reruns its verification rows when it has them.
"""

import json
import os
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openmodels

from . import config, github
from .catalog import parse_catalog, select_version
from .config import StoreList, StoreRecord
from .errors import HubError, IntegrityError, TransferError
from .github import Fetcher, GitHubStore, github_token
from .refs import SUPPORTED_HOSTS, ModelRef, StoreLocation, parse_store

#: Largest model file downloaded, whatever a catalog says. ``OPENMODELS_HUB_MAX_BYTES``
#: changes it.
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024


def max_download_bytes() -> int:
    value = os.environ.get("OPENMODELS_HUB_MAX_BYTES", "")
    return int(value) if value.isdigit() else DEFAULT_MAX_BYTES


@dataclass
class Fetched:
    """A checked model file in the cache, and where it came from."""

    path: Path
    location: StoreLocation
    model: Dict[str, Any]
    version: Dict[str, Any]
    record: StoreRecord
    from_cache: bool
    #: The file's own verification summary (from inspect), None if it has no rows.
    verification: Optional[Dict[str, Any]] = None

    @property
    def format(self) -> str:
        fmt: str = self.version["format"]
        return fmt

    @property
    def fingerprint(self) -> str:
        value: str = self.version["fingerprint"]["value"]
        return value

    @property
    def reference(self) -> str:
        """The full reference of the exact version."""
        return f"{self.location}/{self.model['name']}@{self.version['version']}"


class Stores:
    """Stores and the network, for one command or `load` call."""

    def __init__(self, token: Optional[str] = None, use_gh: bool = True) -> None:
        self.list = StoreList()
        if token is None and use_gh:
            token = github_token()
        self.fetcher = Fetcher(github.client_factory(), token)
        self.notices: List[str] = []

    def close(self) -> None:
        self.fetcher.client.close()

    def __enter__(self) -> "Stores":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # --- stores -------------------------------------------------------------------------

    def _backend(self, location: StoreLocation, ref: Optional[str]) -> GitHubStore:
        if location.host not in SUPPORTED_HOSTS:
            raise HubError(
                f"{location}: stores on {location.host} aren't supported yet"
            )
        return GitHubStore(location, self.fetcher, ref)

    def read_catalog(
        self, location: StoreLocation, ref: Optional[str]
    ) -> Dict[str, Any]:
        """Download and check a store's catalog, and cache it."""
        data = self._backend(location, ref).catalog()
        catalog = parse_catalog(data, str(location))
        config.write_atomic(config.catalog_cache_path(location), data)
        return catalog

    def cached_catalog(self, location: StoreLocation) -> Optional[Dict[str, Any]]:
        path = config.catalog_cache_path(location)
        if not path.exists():
            return None
        try:
            return parse_catalog(path.read_bytes(), str(location))
        except HubError:
            return None

    def add(
        self,
        text: str,
        alias: Optional[str] = None,
        ref: Optional[str] = None,
        save: bool = True,
    ) -> Tuple[StoreRecord, Dict[str, Any]]:
        """Add (or refresh) a store: read its catalog and record it."""
        location = parse_store(text)
        catalog = self.read_catalog(location, ref)
        existing = self.list.by_location(location)
        wanted = alias or (existing.alias if existing else None) or catalog["name"]
        taken = self.list.by_alias(wanted)
        if taken is not None and taken.location != location.full:
            if alias:
                raise HubError(
                    f"the alias {alias!r} is already used by {taken.location}; choose "
                    "another with --name"
                )
            wanted = None  # the catalog's name is taken: no alias, the location works
        record = StoreRecord(
            location=location.full,
            alias=wanted,
            ref=ref if ref is not None else (existing.ref if existing else None),
            name=catalog["name"],
            owner=dict(catalog.get("owner", {})),
            added=existing.added if existing else StoreRecord(location.full).added,
        )
        self.list.put(record)
        if save:
            self.list.save()
        return record, catalog

    def update(self, record: StoreRecord) -> Dict[str, Any]:
        catalog = self.read_catalog(record.store, record.ref)
        record.name = catalog["name"]
        record.owner = dict(catalog.get("owner", {}))
        self.list.put(record)
        self.list.save()
        return catalog

    def remove(self, record: StoreRecord) -> None:
        self.list.remove(record)
        self.list.save()
        path = config.catalog_cache_path(record.store)
        if path.exists():
            path.unlink()

    # --- models -------------------------------------------------------------------------

    def resolve(self, ref: ModelRef) -> Tuple[StoreRecord, Dict[str, Any]]:
        """The store record and a fresh catalog for a reference. A store that wasn't added
        is recorded, as `store add` would. Without network, the cached catalog is used.
        """
        if ref.is_hub:
            raise HubError(
                f"{ref}: Hub references aren't supported yet; name a store model "
                "(gh:owner/repo/model) or pass --store ALIAS"
            )
        assert ref.store is not None
        record = self.list.by_location(ref.store)
        if record is None:
            record, catalog = self.add(ref.store.full)
            owner = _owner_text(record)
            self.notices.append(
                f"Added store {record.location}"
                + (f" as {record.alias!r}" if record.alias else "")
                + f", published by {owner}. Remove it with "
                f"`openmodels store remove {record.alias or record.location}`."
            )
            return record, catalog
        try:
            catalog = self.update(record)
        except TransferError as e:
            cached = self.cached_catalog(ref.store)
            if cached is None:
                raise
            self.notices.append(f"Using the cached catalog of {record.location}: {e}")
            catalog = cached
        return record, catalog

    def fetch(
        self,
        ref: ModelRef,
        serializer: Any = None,
    ) -> Fetched:
        """Get a model file, checked, into the cache (see the module docstring)."""
        record, catalog = self.resolve(ref)
        location = record.store
        model, version = select_version(catalog, ref.model, ref.selector, str(location))
        expected = version["fingerprint"]["value"]
        size = version["size"]
        fmt = version["format"]
        source = f"{location}/{model['name']}@{version['version']}"
        cap = max_download_bytes()
        if size > cap:
            raise TransferError(
                f"{source} is {size} bytes, over the {cap} allowed "
                "(set OPENMODELS_HUB_MAX_BYTES to raise it)"
            )
        path = config.model_cache_path(expected, fmt)
        from_cache = path.exists()
        if from_cache:
            try:
                summary = _check_file(path.read_bytes(), version, source, serializer)
            except _DamagedFile:
                path.unlink()  # a damaged cache entry: download it again
                from_cache = False
        if not from_cache:
            data = self._backend(location, record.ref).file(version["url"], size)
            summary = _check_file(data, version, source, serializer)
            config.write_atomic(path, data)
        return Fetched(path, location, model, version, record, from_cache, summary)


def _owner_text(record: StoreRecord) -> str:
    owner = record.owner or {}
    name = owner.get("name") or "an unnamed owner"
    url = owner.get("url")
    return f"{name} ({url})" if url else str(name)


class _DamagedFile(IntegrityError):
    """The bytes aren't the catalog's file (size, encoding or fingerprint)."""


def _check_file(
    data: bytes, version: Dict[str, Any], source: str, serializer: Any
) -> Optional[Dict[str, Any]]:
    """Steps 2 and 3 of the module docstring. Raises `IntegrityError`, `_DamagedFile` when
    the bytes aren't the file the catalog lists."""
    if len(data) != version["size"]:
        raise _DamagedFile(
            f"{source}: got {len(data)} bytes, the catalog says {version['size']}; "
            "refused"
        )
    fmt = version["format"]
    try:
        # Setup warnings (registry, plugins) are noise here; problems are checked below.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            report = openmodels.inspect(data, format_name=fmt, serializer=serializer)
    except Exception as e:  # unreadable data: never build anything from it
        raise _DamagedFile(f"{source}: can't be read as {fmt} ({e}); refused") from e
    found = report.to_dict()
    computed = found["fingerprint"]["computed"]
    expected = version["fingerprint"]["value"]
    if computed != expected:
        raise _DamagedFile(
            f"{source}: fingerprint {computed[:16]}... doesn't match the catalog's "
            f"{expected[:16]}...; refused"
        )
    if not report.ok:
        raise IntegrityError(
            f"{source}: refused before loading: " + "; ".join(found["problems"])
        )
    summary: Optional[Dict[str, Any]] = found["verification"]
    return summary


def load_model(fetched: Fetched, serializer: Any = None, verify: Any = None) -> Any:
    """Build the model from a checked file. `verify` as in ``SerializationManager.load``:
    None reruns the file's verification rows when it has them."""
    from openmodels import SerializationManager, SklearnSerializer

    manager = SerializationManager(serializer or SklearnSerializer())
    return manager.load(fetched.path, format_name=fetched.format, verify=verify)


def parse_cached(record: StoreRecord) -> Optional[Dict[str, Any]]:
    """A store's cached catalog, for offline listing and search."""
    path = config.catalog_cache_path(record.store)
    if not path.exists():
        return None
    try:
        data: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    except ValueError:
        return None


__all__ = [
    "Fetched",
    "Stores",
    "load_model",
    "max_download_bytes",
    "parse_cached",
]
