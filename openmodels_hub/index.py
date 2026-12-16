"""Building a store's catalog from its files: ``openmodels store index``.

A store repository holds:

- ``store.toml``: the store's name and owner, and per model its description, license, keywords,
  tags and the versions published as release assets;
- ``models/<name>/<version>/<file>``: one model file per version (JSON, YAML or msgpack).

Everything else in the catalog comes from the files themselves, read with openmodels without
loading them. The output is deterministic: models by name, versions newest first, and a
version keeps the ``published`` date it was first indexed with.
"""

import json
import math
import tomllib
import warnings
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import openmodels
from packaging.version import InvalidVersion, Version

from .catalog import CATALOG_FILE, SCHEMA_VERSION, catalog_problems
from .errors import HubError
from .refs import NAME_PATTERN, VERSION_PATTERN

#: File suffixes and the openmodels format they hold. Pickle is listed only to refuse it.
SUFFIX_FORMATS = {
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".msgpack": "msgpack",
    ".mpk": "msgpack",
    ".pkl": "pickle",
    ".pickle": "pickle",
}

SETTINGS_FILE = "store.toml"
MODELS_DIR = "models"

_STORE_KEYS = {"name", "description", "homepage", "owner", "models"}
_OWNER_KEYS = {"name", "url", "email"}
_MODEL_KEYS = {"description", "license", "keywords", "tags", "assets"}
_ASSET_KEYS = {"version", "url"}
_FORMATS = {"json", "yaml", "msgpack"}


class SettingsError(HubError):
    """A ``store.toml`` that can't be used."""


@dataclass
class IndexResult:
    """What indexing found. ``problems`` make the index fail; ``notes`` are warnings."""

    catalog: Optional[Dict[str, Any]] = None
    problems: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems and self.catalog is not None

    @property
    def text(self) -> str:
        assert self.catalog is not None
        return catalog_text(self.catalog)


def catalog_text(catalog: Dict[str, Any]) -> str:
    """The catalog as written: two-space indent, UTF-8, a final newline."""
    return json.dumps(catalog, indent=2, ensure_ascii=False) + "\n"


# --- settings -------------------------------------------------------------------------------


def _unknown(where: str, found: Dict[str, Any], allowed: Set[str]) -> None:
    extra = sorted(set(found) - allowed)
    if extra:
        raise SettingsError(
            f"{SETTINGS_FILE}: unknown key{'s' if len(extra) > 1 else ''} in {where}: "
            + ", ".join(extra)
        )


def read_settings(root: Path) -> Dict[str, Any]:
    """Read and check ``store.toml``. Unknown keys are errors, to catch typos."""
    path = root / SETTINGS_FILE
    if not path.exists():
        raise SettingsError(
            f"no {SETTINGS_FILE} in {root}: it holds the store's name and owner"
        )
    try:
        settings = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SettingsError(f"{SETTINGS_FILE}: {e}") from e
    _unknown("the top level", settings, _STORE_KEYS)
    if not isinstance(settings.get("name"), str):
        raise SettingsError(f'{SETTINGS_FILE}: name = "<store name>" is required')
    owner = settings.get("owner", {})
    if not isinstance(owner, dict):
        raise SettingsError(f"{SETTINGS_FILE}: [owner] must be a table")
    _unknown("[owner]", owner, _OWNER_KEYS)
    models = settings.get("models", {})
    if not isinstance(models, dict):
        raise SettingsError(f"{SETTINGS_FILE}: [models.<name>] must be tables")
    for name, model in models.items():
        if not isinstance(model, dict):
            raise SettingsError(f"{SETTINGS_FILE}: [models.{name}] must be a table")
        _unknown(f"[models.{name}]", model, _MODEL_KEYS)
        for asset in model.get("assets", []):
            if not isinstance(asset, dict):
                raise SettingsError(
                    f"{SETTINGS_FILE}: [[models.{name}.assets]] must be tables"
                )
            _unknown(f"[[models.{name}.assets]]", asset, _ASSET_KEYS)
            if not (isinstance(asset.get("version"), str) and "url" in asset):
                raise SettingsError(
                    f"{SETTINGS_FILE}: each [[models.{name}.assets]] needs version "
                    "(a string) and url"
                )
    return settings


# --- entries --------------------------------------------------------------------------------


def numeric_axis(names: Any) -> Optional[Dict[str, float]]:
    """First and last value of feature names that form an axis: at least two, all numbers,
    strictly increasing or strictly decreasing (wavenumbers, wavelengths). None otherwise,
    e.g. for tabular column names."""
    if not isinstance(names, list) or len(names) < 2:
        return None
    try:
        values = [float(n) for n in names]
    except (TypeError, ValueError):
        return None
    if any(math.isnan(v) or math.isinf(v) for v in values):
        return None
    steps = [b - a for a, b in zip(values, values[1:])]
    if not (all(s > 0 for s in steps) or all(s < 0 for s in steps)):
        return None
    return {"first": values[0], "last": values[-1]}


def catalog_signature(signature: Dict[str, Any]) -> Dict[str, Any]:
    """``openmodels.signature()`` as the catalog holds it: without per-feature names, and
    with the first and last value of a numeric axis (HS.1). Other names (tabular columns)
    stay in the file only; the catalog keeps their count."""
    contract = json.loads(json.dumps(signature))  # a deep copy of plain JSON
    inputs = contract.get("inputs")
    if isinstance(inputs, dict):
        axis = numeric_axis(inputs.pop("feature_names", None))
        if axis is not None:
            inputs["axis"] = axis
    result: Dict[str, Any] = contract
    return result


def version_entry(
    data: bytes,
    fmt: str,
    version: str,
    url: str,
    serializer: Any = None,
    verify: bool = False,
) -> Tuple[Optional[Dict[str, Any]], List[str], List[str]]:
    """A catalog version entry for a model file, and its problems and notes."""
    where = f"{url}"
    problems: List[str] = []
    notes: List[str] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            report = openmodels.inspect(data, format_name=fmt, serializer=serializer)
            signature = openmodels.signature(
                data, format_name=fmt, serializer=serializer
            )
    except Exception as e:
        return None, [f"{where}: can't be read as {fmt}: {e}"], notes
    found = report.to_dict()
    problems.extend(f"{where}: {p}" for p in found["problems"])
    if found["fingerprint"]["stored"] is None:
        notes.append(
            f"{where}: no stored fingerprint; save it with openmodels 0.4 or later so the "
            "file checks itself on load"
        )
    if found["verification"]:
        notes.append(
            f"{where}: embeds {found['verification']['rows']} verification rows; anyone who "
            "can read the store can read them"
        )
    if verify:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                result = openmodels.verify(data, format_name=fmt, serializer=serializer)
            except Exception as e:
                problems.append(f"{where}: verification couldn't run: {e}")
            else:
                if not found["verification"]:
                    notes.append(f"{where}: no verification rows to rerun")
                elif not result.ok:
                    problems.append(
                        f"{where}: verification failed: " + "; ".join(result.failures())
                    )
    entry: Dict[str, Any] = {
        "version": version,
        "url": url,
        "format": fmt,
    }
    format_version = found["format"]["version"]
    if isinstance(format_version, (int, float)) and not isinstance(
        format_version, bool
    ):
        entry["format_version"] = format_version
    entry["size"] = len(data)
    entry["fingerprint"] = {
        "algorithm": "sha256",
        "value": found["fingerprint"]["computed"],
    }
    entry["signature"] = catalog_signature(signature)
    if found["verification"]:
        entry["verification"] = found["verification"]
    packages = found["metadata"].get("packages")
    if isinstance(packages, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in packages.items()
    ):
        entry["packages"] = dict(sorted(packages.items()))
    return entry, problems, notes


def _version_key(label: str) -> Tuple[int, Any]:
    """Newest first: PEP 440 versions by value, then other labels by text."""
    try:
        return (1, Version(label))
    except InvalidVersion:
        return (0, label)


def _previous_entries(previous: Optional[Dict[str, Any]]) -> Dict[Tuple[str, str], Any]:
    """(model, version) -> entry, from the catalog being replaced."""
    found: Dict[Tuple[str, str], Any] = {}
    if not isinstance(previous, dict):
        return found
    for model in previous.get("models", []) or []:
        if not isinstance(model, dict):
            continue
        for entry in model.get("versions", []) or []:
            if isinstance(entry, dict) and isinstance(entry.get("version"), str):
                found[(str(model.get("name")), entry["version"])] = entry
    return found


def _repo_files(root: Path, result: IndexResult) -> Dict[str, Dict[str, Path]]:
    """models/<name>/<version>/<file> -> {name: {version: path}}, with layout problems."""
    found: Dict[str, Dict[str, Path]] = {}
    base = root / MODELS_DIR
    if not base.is_dir():
        return found
    for model_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        name = model_dir.name
        if not NAME_PATTERN.match(name):
            result.problems.append(
                f"{MODELS_DIR}/{name}: model names are lowercase letters, digits, '.', '_' "
                "and '-'"
            )
            continue
        for version_dir in sorted(p for p in model_dir.iterdir() if p.is_dir()):
            where = f"{MODELS_DIR}/{name}/{version_dir.name}"
            if not VERSION_PATTERN.match(version_dir.name):
                result.problems.append(f"{where}: not a valid version label")
                continue
            files = sorted(
                p for p in version_dir.iterdir() if p.is_file() and p.name[0] != "."
            )
            if len(files) != 1:
                result.problems.append(
                    f"{where}: needs exactly one model file, found {len(files)}"
                )
                continue
            found.setdefault(name, {})[version_dir.name] = files[0]
    return found


@dataclass
class _Indexer:
    """The state of one `build_catalog` run."""

    root: Path
    serializer: Any
    old: Dict[Tuple[str, str], Any]
    asset_reader: Any
    refresh_assets: bool
    verify: bool
    today: str
    result: IndexResult

    def _add(
        self, found: Tuple[Optional[Dict[str, Any]], List[str], List[str]]
    ) -> Optional[Dict[str, Any]]:
        entry, problems, notes = found
        self.result.problems.extend(problems)
        self.result.notes.extend(notes)
        return entry

    def repo_entry(self, version: str, path: Path) -> Optional[Dict[str, Any]]:
        fmt = SUFFIX_FORMATS.get(path.suffix.lower())
        url = path.relative_to(self.root).as_posix()
        if fmt not in _FORMATS:
            self.result.problems.append(
                f"{url}: use .json, .yaml or .msgpack"
                + (" (pickle isn't allowed in a store)" if fmt == "pickle" else "")
            )
            return None
        assert fmt is not None
        return self._add(
            version_entry(
                path.read_bytes(), fmt, version, url, self.serializer, self.verify
            )
        )

    def asset_entry(self, name: str, asset: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        version, url = asset["version"], asset["url"]
        where = f"{name} {version} ({url})"
        if not isinstance(url, str) or not url.startswith("https://"):
            self.result.problems.append(f"{where}: an asset url must be https")
            return None
        reuse = self.old.get((name, version))
        if reuse is not None and reuse.get("url") == url and not self.refresh_assets:
            return dict(reuse)
        last = url.rsplit("/", 1)[-1]
        fmt = SUFFIX_FORMATS.get(
            "." + last.rsplit(".", 1)[-1].lower() if "." in last else ""
        )
        if fmt not in _FORMATS:
            self.result.problems.append(
                f"{where}: the file name must end in .json, .yaml or .msgpack"
            )
            return None
        assert fmt is not None
        if self.asset_reader is None:
            self.result.problems.append(
                f"{where}: not indexed yet and can't be downloaded"
            )
            return None
        try:
            data = self.asset_reader(url)
        except HubError as e:
            self.result.problems.append(f"{where}: {e}")
            return None
        return self._add(
            version_entry(data, fmt, version, url, self.serializer, self.verify)
        )

    def model(
        self, name: str, meta: Dict[str, Any], files: Dict[str, Path]
    ) -> Optional[Dict[str, Any]]:
        entries: Dict[str, Dict[str, Any]] = {}
        for version, path in files.items():
            entry = self.repo_entry(version, path)
            if entry is not None:
                entries[version] = entry
        for asset in meta.get("assets", []):
            if asset["version"] in files:
                self.result.problems.append(
                    f"{name} {asset['version']}: both a repository file and an asset"
                )
                continue
            entry = self.asset_entry(name, asset)
            if entry is not None:
                entries[asset["version"]] = entry
        if not entries:
            return None
        for version, entry in entries.items():
            before = self.old.get((name, version)) or {}
            same = before.get("fingerprint") == entry["fingerprint"]
            published = before.get("published")
            entry["published"] = (
                published if same and isinstance(published, str) else self.today
            )
        ordered = sorted(entries, key=_version_key, reverse=True)
        model: Dict[str, Any] = {"name": name}
        for key in ("description", "license", "keywords"):
            if key in meta:
                model[key] = meta[key]
        model["tags"] = dict(meta.get("tags", {})) or {"latest": ordered[0]}
        model["versions"] = [entries[v] for v in ordered]
        return model


def build_catalog(
    root: Path,
    serializer: Any = None,
    previous: Optional[Dict[str, Any]] = None,
    asset_reader: Any = None,
    refresh_assets: bool = False,
    verify: bool = False,
    today: Optional[str] = None,
) -> IndexResult:
    """Build the catalog of the store at `root`.

    Parameters
    ----------
    previous : dict, optional
        The catalog being replaced: versions keep their ``published`` date, and release
        assets whose URL is unchanged keep their entry unless `refresh_assets`.
    asset_reader : callable, optional
        ``url -> bytes`` for release assets, with its own size limit. Needed for assets
        not in `previous`.
    verify : bool
        Load each file and rerun its verification rows; failures are problems.
    """
    result = IndexResult()
    try:
        settings = read_settings(root)
    except SettingsError as e:
        result.problems.append(str(e))
        return result
    indexer = _Indexer(
        root,
        serializer,
        _previous_entries(previous),
        asset_reader,
        refresh_assets,
        verify,
        today or date.today().isoformat(),
        result,
    )
    repo_files = _repo_files(root, result)
    model_settings: Dict[str, Dict[str, Any]] = settings.get("models", {})
    models: List[Dict[str, Any]] = []
    for name in sorted(set(repo_files) | set(model_settings)):
        meta = model_settings.get(name, {})
        if name not in model_settings:
            result.notes.append(
                f"{name}: not in {SETTINGS_FILE}; add [models.{name}] with a "
                "description and license"
            )
        elif "license" not in meta:
            result.notes.append(f"{name}: no license in {SETTINGS_FILE}")
        model = indexer.model(name, meta, repo_files.get(name, {}))
        if model is not None:
            models.append(model)
        elif name not in repo_files:
            result.problems.append(f"{name}: in {SETTINGS_FILE} but has no versions")

    catalog: Dict[str, Any] = {"schema": SCHEMA_VERSION, "name": settings["name"]}
    if settings.get("owner"):
        catalog["owner"] = settings["owner"]
    for key in ("description", "homepage"):
        if key in settings:
            catalog[key] = settings[key]
    catalog["models"] = models
    result.problems.extend(f"{CATALOG_FILE}: {p}" for p in catalog_problems(catalog))
    result.catalog = catalog
    return result


def read_previous(root: Path) -> Optional[Dict[str, Any]]:
    """The catalog currently in the store, if it parses as JSON."""
    path = root / CATALOG_FILE
    if not path.exists():
        return None
    try:
        value: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return value
    except ValueError:
        return None
