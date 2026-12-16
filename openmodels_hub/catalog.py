"""The store catalog format: ``openmodels-store.json``, described in ``docs/stores.md``.

The JSON Schema ships with the package, so the ``store`` commands and the ``validate-store``
action check catalogs against the same file the docs publish.
"""

import json
from functools import lru_cache
from importlib import resources
from typing import Any, Dict, List, Tuple

from jsonschema import Draft202012Validator

from .errors import CatalogError, NotFoundError
from .refs import Selector

#: The catalog's file name, at the root of a store.
CATALOG_FILE = "openmodels-store.json"

#: Value of the catalog's ``schema`` field for this format version.
SCHEMA_VERSION = "openmodels-store/1"

#: Largest catalog the client reads, in bytes.
MAX_CATALOG_BYTES = 16 * 1024 * 1024

_SCHEMA_RESOURCE = "openmodels-store-1.schema.json"


def catalog_schema() -> Dict[str, Any]:
    """The JSON Schema (draft 2020-12) of a version 1 store catalog."""
    text = (
        resources.files("openmodels_hub")
        .joinpath("schemas", _SCHEMA_RESOURCE)
        .read_text(encoding="utf-8")
    )
    schema: Dict[str, Any] = json.loads(text)
    return schema


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    return Draft202012Validator(catalog_schema())


def catalog_problems(catalog: Any) -> List[str]:
    """Everything wrong with a catalog: schema errors, then the reader rules the schema
    can't express (unique model names and versions, tags pointing to listed versions).
    """
    if isinstance(catalog, dict):
        schema = catalog.get("schema")
        if (
            isinstance(schema, str)
            and schema.startswith("openmodels-store/")
            and schema != SCHEMA_VERSION
        ):
            return [
                f"the catalog is {schema}; this openmodels-hub reads {SCHEMA_VERSION} "
                "(upgrade openmodels-hub)"
            ]
    problems = [
        f"{'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
        for e in sorted(_validator().iter_errors(catalog), key=lambda e: list(e.path))
    ]
    if problems:
        return problems
    seen_models = set()
    for model in catalog["models"]:
        name = model["name"]
        if name in seen_models:
            problems.append(f"model {name!r} is listed more than once")
        seen_models.add(name)
        versions = [v["version"] for v in model["versions"]]
        for v in sorted({v for v in versions if versions.count(v) > 1}):
            problems.append(f"model {name!r}: version {v!r} is listed more than once")
        for tag, version in model.get("tags", {}).items():
            if version not in versions:
                problems.append(
                    f"model {name!r}: tag {tag!r} points to {version!r}, which isn't listed"
                )
    return problems


def parse_catalog(data: bytes, source: str) -> Dict[str, Any]:
    """Read and check a catalog. Raises `CatalogError` naming `source` on any problem."""
    try:
        catalog = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise CatalogError(f"{source}: the catalog isn't valid JSON ({e})") from e
    problems = catalog_problems(catalog)
    if problems:
        shown = "; ".join(problems[:5])
        more = f" (and {len(problems) - 5} more)" if len(problems) > 5 else ""
        raise CatalogError(f"{source}: invalid catalog: {shown}{more}")
    result: Dict[str, Any] = catalog
    return result


def find_model(catalog: Dict[str, Any], name: str, source: str) -> Dict[str, Any]:
    for model in catalog["models"]:
        if model["name"] == name:
            found: Dict[str, Any] = model
            return found
    raise NotFoundError(f"{source} has no model {name!r}")


def default_version(model: Dict[str, Any]) -> Dict[str, Any]:
    """The version the ``latest`` tag points to, else the first listed."""
    latest = model.get("tags", {}).get("latest")
    for entry in model["versions"]:
        if entry["version"] == latest:
            found: Dict[str, Any] = entry
            return found
    first: Dict[str, Any] = model["versions"][0]
    return first


def select_version(
    catalog: Dict[str, Any], name: str, selector: Selector, source: str
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The model entry and the version entry a selector picks."""
    model = find_model(catalog, name, source)
    versions = model["versions"]
    listed = ", ".join(v["version"] for v in versions)
    if selector.kind == "fingerprint":
        for entry in versions:
            if entry["fingerprint"]["value"] == selector.value:
                return model, entry
        raise NotFoundError(
            f"{source}/{name}: no version has fingerprint {selector.value}"
        )
    if selector.kind == "version":
        wanted = selector.value
    else:
        tag = selector.value if selector.kind == "tag" else "latest"
        tags = model.get("tags", {})
        if tag not in tags:
            known = ", ".join(sorted(tags)) or "none"
            raise NotFoundError(
                f"{source}/{name}: no tag {tag!r} (tags: {known}; versions: {listed}); "
                "name a version with @<version>"
            )
        wanted = tags[tag]
    for entry in versions:
        if entry["version"] == wanted:
            return model, entry
    raise NotFoundError(f"{source}/{name}: no version {wanted!r} (versions: {listed})")
