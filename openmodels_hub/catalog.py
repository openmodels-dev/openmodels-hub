"""The store catalog format: ``openmodels-store.json``, described in ``docs/stores.md``.

The JSON Schema ships with the package, so the ``store`` commands and the ``validate-store``
action check catalogs against the same file the docs publish.
"""

import json
from importlib import resources
from typing import Any, Dict

#: The catalog's file name, at the root of a store.
CATALOG_FILE = "openmodels-store.json"

#: Value of the catalog's ``schema`` field for this format version.
SCHEMA_VERSION = "openmodels-store/1"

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
