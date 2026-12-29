"""Where openmodels-hub keeps its files.

- the store list, ``stores.json``, in the user config folder;
- the keys saved by `openmodels login`, ``credentials.json``, in the same folder;
- cached catalogs and model files in the user cache folder. Model files are cached by
  fingerprint, so a model reached through two stores is stored once.

``OPENMODELS_HUB_HOME`` puts both under one folder (``config/`` and ``cache/``).
"""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from platformdirs import user_cache_dir, user_config_dir

from .errors import HubError, NotFoundError
from .refs import StoreLocation, parse_store

_APP = "openmodels-hub"


def config_dir() -> Path:
    home = os.environ.get("OPENMODELS_HUB_HOME")
    if home:
        return Path(home) / "config"
    return Path(user_config_dir(_APP, appauthor=False))


def cache_dir() -> Path:
    home = os.environ.get("OPENMODELS_HUB_HOME")
    if home:
        return Path(home) / "cache"
    return Path(user_cache_dir(_APP, appauthor=False))


def credentials_path() -> Path:
    return config_dir() / "credentials.json"


def write_atomic(path: Path, data: bytes) -> None:
    """Write `data` to `path` through a temporary file in the same folder, so readers never
    see a partial file. On Linux and macOS, only the user can read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@dataclass
class StoreRecord:
    """A store the user added (or pulled from). ``location`` is the full form."""

    location: str
    alias: Optional[str] = None
    ref: Optional[str] = None
    name: Optional[str] = None  # the catalog's own name
    owner: Dict[str, Any] = field(default_factory=dict)
    added: str = field(default_factory=lambda: date.today().isoformat())

    @property
    def store(self) -> StoreLocation:
        return parse_store(self.location)


class StoreList:
    """The stores in ``stores.json``."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or config_dir() / "stores.json"
        self.records: List[StoreRecord] = []
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.records = [StoreRecord(**r) for r in data.get("stores", [])]
            except (ValueError, TypeError) as e:
                raise HubError(f"{self.path}: unreadable store list ({e})") from e

    def save(self) -> None:
        data = {"stores": [asdict(r) for r in self.records]}
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        write_atomic(self.path, text.encode("utf-8"))

    def by_location(self, location: StoreLocation) -> Optional[StoreRecord]:
        for record in self.records:
            if record.location == location.full:
                return record
        return None

    def by_alias(self, alias: str) -> Optional[StoreRecord]:
        for record in self.records:
            if record.alias == alias:
                return record
        return None

    def find(self, name: str) -> StoreRecord:
        """A store by alias or location (any accepted form)."""
        record = self.by_alias(name)
        if record is None and ("/" in name or ":" in name):
            record = self.by_location(parse_store(name))
        if record is None:
            raise NotFoundError(
                f"no store {name!r}; `openmodels store list` shows the stores you added"
            )
        return record

    def put(self, record: StoreRecord) -> None:
        for i, existing in enumerate(self.records):
            if existing.location == record.location:
                self.records[i] = record
                return
        self.records.append(record)

    def remove(self, record: StoreRecord) -> None:
        self.records = [r for r in self.records if r.location != record.location]


def catalog_cache_path(location: StoreLocation) -> Path:
    return cache_dir().joinpath(
        "catalogs", location.host, *location.repo, "catalog.json"
    )


def model_cache_path(fingerprint: str, format_name: str) -> Path:
    return cache_dir() / "models" / "sha256" / f"{fingerprint}.{format_name}"
