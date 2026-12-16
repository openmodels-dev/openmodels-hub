import copy
import json
from pathlib import Path
from typing import Any, Dict

import numpy as np
import openmodels
import pytest
from jsonschema import Draft202012Validator
from openmodels import SerializationManager, SklearnSerializer
from sklearn.cross_decomposition import PLSRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from openmodels_hub.catalog import SCHEMA_VERSION, catalog_schema

EXAMPLE = Path(__file__).parent / "data" / "openmodels-store.json"


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = catalog_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.fixture
def example() -> Dict[str, Any]:
    data: Dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    return data


def _version(catalog: Dict[str, Any]) -> Dict[str, Any]:
    entry: Dict[str, Any] = catalog["models"][0]["versions"][0]
    return entry


def test_schema_field_matches_constant(example: Dict[str, Any]) -> None:
    assert example["schema"] == SCHEMA_VERSION
    assert catalog_schema()["properties"]["schema"]["const"] == SCHEMA_VERSION


def test_example_is_valid(
    validator: Draft202012Validator, example: Dict[str, Any]
) -> None:
    validator.validate(example)


def test_entry_without_fingerprint_is_rejected(
    validator: Draft202012Validator, example: Dict[str, Any]
) -> None:
    del _version(example)["fingerprint"]
    assert not validator.is_valid(example)


def test_unknown_fields_are_allowed(
    validator: Draft202012Validator, example: Dict[str, Any]
) -> None:
    # The Hub's sync manifest extends the catalog with its own fields.
    example["channel"] = "prod"
    _version(example)["encryption"] = {"scheme": "for-device"}
    assert validator.is_valid(example)


@pytest.mark.parametrize(
    "url",
    [
        "models/soil-oc/1.2.0/model.json",
        "model.json",
        "models/a..b/model.json",
        "https://github.com/acme/store/releases/download/v1/model.json",
    ],
)
def test_file_urls_accepted(
    validator: Draft202012Validator, example: Dict[str, Any], url: str
) -> None:
    _version(example)["url"] = url
    assert validator.is_valid(example)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/model.json",
        "file:///etc/passwd",
        "/abs/model.json",
        "//example.com/model.json",
        "../outside/model.json",
        "models/../../outside.json",
        "models/..",
        "models\\soil\\model.json",
        "model.json?raw=1",
        "",
    ],
)
def test_unsafe_file_urls_rejected(
    validator: Draft202012Validator, example: Dict[str, Any], url: str
) -> None:
    _version(example)["url"] = url
    assert not validator.is_valid(example)


def test_pickle_is_not_allowed(
    validator: Draft202012Validator, example: Dict[str, Any]
) -> None:
    _version(example)["format"] = "pickle"
    assert not validator.is_valid(example)


@pytest.mark.parametrize(
    "path, value",
    [
        (("schema",), "openmodels-store/2"),
        (("name",), "Acme Spectra"),
        (("models", 0, "name"), "../soil"),
        (("models", 0, "versions"), []),
        (("models", 0, "versions", 0, "size"), 0),
        (("models", 0, "versions", 0, "fingerprint", "algorithm"), "md5"),
        (("models", 0, "versions", 0, "fingerprint", "value"), "88DB"),
        (("models", 0, "versions", 0, "published"), "7 Dec 2026"),
    ],
)
def test_invalid_values_rejected(
    validator: Draft202012Validator,
    example: Dict[str, Any],
    path: tuple,  # type: ignore[type-arg]
    value: Any,
) -> None:
    target: Any = example
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert not validator.is_valid(example)


def _catalog_entry(path: Path, version: str) -> Dict[str, Any]:
    """A version entry built from what openmodels reports, as ``store index`` will."""
    contract = copy.deepcopy(openmodels.signature(str(path)))
    names = contract.get("inputs", {}).pop("feature_names", None)
    if names:
        try:
            contract["inputs"]["axis"] = {
                "first": float(names[0]),
                "last": float(names[-1]),
            }
        except ValueError:
            pass  # not a numeric axis: the names stay in the file only
    report = openmodels.inspect(str(path)).to_dict()
    entry: Dict[str, Any] = {
        "version": version,
        "url": path.name,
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


def test_entries_from_real_files_are_valid(
    validator: Draft202012Validator, tmp_path: Path
) -> None:
    rng = np.random.default_rng(0)
    X = rng.normal(size=(30, 20))
    y = X[:, 0] + rng.normal(size=30) * 0.1
    manager = SerializationManager(SklearnSerializer())

    spectral = make_pipeline(StandardScaler(), PLSRegression(n_components=2)).fit(X, y)
    axis = [str(4000 - 150 * i) for i in range(20)]
    manager.save(spectral, tmp_path / "pls.json", feature_names=axis, verify=X[:5])

    classifier = LogisticRegression().fit(X, (y > 0).astype(int))
    manager.save(classifier, tmp_path / "clf.json")

    pls = _catalog_entry(tmp_path / "pls.json", "1.0.0")
    clf = _catalog_entry(tmp_path / "clf.json", "0.1.0")
    catalog = {
        "schema": SCHEMA_VERSION,
        "name": "probe",
        "models": [
            {"name": "pls", "versions": [pls]},
            {"name": "clf", "versions": [clf]},
        ],
    }
    validator.validate(catalog)
    assert pls["signature"]["inputs"]["axis"] == {"first": 4000.0, "last": 1150.0}
    assert "feature_names" not in pls["signature"]["inputs"]
    assert clf["signature"]["outputs"]["classes"] == [0, 1]
