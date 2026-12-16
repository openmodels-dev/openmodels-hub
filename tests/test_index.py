import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import openmodels
import pytest
from conftest import RAW, Models
from helpers import FakeGitHub
from openmodels import SerializationManager, SklearnSerializer
from openmodels import cli as openmodels_cli
from sklearn.cross_decomposition import PLSRegression
from sklearn.linear_model import LogisticRegression

from openmodels_hub.catalog import catalog_problems
from openmodels_hub.index import build_catalog, catalog_text

SETTINGS = """\
name = "acme-spectra"
description = "Test store"

[owner]
name = "ACME Labs"
url = "https://github.com/acme"

[models.clf]
description = "Toy classifier"
license = "CC-BY-4.0"
keywords = ["soil"]
"""


def run(argv: List[str], capsys: pytest.CaptureFixture[str]) -> tuple:
    code = openmodels_cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def place(root: Path, name: str, version: str, source: Path) -> Path:
    target = root / "models" / name / version / f"model{source.suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return target


@pytest.fixture
def store_dir(tmp_path: Path, models: Models) -> Path:
    root = tmp_path / "store"
    root.mkdir()
    (root / "store.toml").write_text(SETTINGS, encoding="utf-8")
    place(root, "clf", "1.0.0", models.path_v1)
    place(root, "clf", "1.1.0", models.path_v2)
    return root


def catalog_of(root: Path) -> Dict[str, Any]:
    data: Dict[str, Any] = json.loads(
        (root / "openmodels-store.json").read_text(encoding="utf-8")
    )
    return data


# --- building ---------------------------------------------------------------------------


def test_index_writes_a_valid_catalog_from_the_files(
    store_dir: Path, models: Models, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(["store", "index", str(store_dir)], capsys)
    assert code == 0, err
    assert "1 models, 2 versions" in out
    catalog = catalog_of(store_dir)
    assert catalog_problems(catalog) == []
    assert catalog["name"] == "acme-spectra"
    assert catalog["owner"] == {"name": "ACME Labs", "url": "https://github.com/acme"}
    model = catalog["models"][0]
    assert model["license"] == "CC-BY-4.0" and model["keywords"] == ["soil"]
    assert model["tags"] == {"latest": "1.1.0"}
    assert [v["version"] for v in model["versions"]] == ["1.1.0", "1.0.0"]
    newest = model["versions"][0]
    assert newest["url"] == "models/clf/1.1.0/model.json"
    assert newest["size"] == models.path_v2.stat().st_size
    assert newest["fingerprint"]["value"] == openmodels.fingerprint(str(models.path_v2))
    assert newest["signature"]["outputs"]["task"] == "classification"
    assert newest["verification"]["rows"] == 4
    assert newest["packages"]["sklearn"]
    # Verification rows are readable by anyone who reads the store: said, not refused.
    assert "embeds 4 verification rows" in err


def test_running_twice_gives_an_identical_catalog(
    store_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["store", "index", str(store_dir)], capsys)[0] == 0
    first = (store_dir / "openmodels-store.json").read_bytes()
    code, out, _ = run(["store", "index", str(store_dir)], capsys)
    assert code == 0 and "already up to date" in out
    assert (store_dir / "openmodels-store.json").read_bytes() == first


def test_published_date_is_kept_for_unchanged_versions(
    store_dir: Path, tmp_path: Path, models: Models
) -> None:
    first = build_catalog(store_dir, today="2026-12-01")
    assert first.ok, first.problems
    place(store_dir, "clf", "2.0.0", models.path_v1)  # a new version, later
    second = build_catalog(store_dir, previous=first.catalog, today="2026-12-20")
    assert second.ok, second.problems
    published = {
        v["version"]: v["published"] for v in second.catalog["models"][0]["versions"]
    }
    assert published == {
        "2.0.0": "2026-12-20",
        "1.1.0": "2026-12-01",
        "1.0.0": "2026-12-01",
    }


def test_versions_sort_by_value_not_text(store_dir: Path, models: Models) -> None:
    place(store_dir, "clf", "1.10.0", models.path_v1)
    place(store_dir, "clf", "1.9.0", models.path_v1)
    result = build_catalog(store_dir)
    assert result.ok, result.problems
    model = result.catalog["models"][0]
    assert [v["version"] for v in model["versions"]][:2] == ["1.10.0", "1.9.0"]
    assert model["tags"] == {"latest": "1.10.0"}


def test_tags_from_settings(store_dir: Path) -> None:
    settings = SETTINGS + 'tags = { latest = "1.0.0", beta = "1.1.0" }\n'
    (store_dir / "store.toml").write_text(settings, encoding="utf-8")
    result = build_catalog(store_dir)
    assert result.ok, result.problems
    assert result.catalog["models"][0]["tags"] == {"latest": "1.0.0", "beta": "1.1.0"}


def test_spectral_axis_is_summarised(tmp_path: Path) -> None:
    root = tmp_path / "store"
    root.mkdir()
    (root / "store.toml").write_text('name = "spectra"\n', encoding="utf-8")
    rng = np.random.default_rng(1)
    X = rng.normal(size=(20, 30))
    pls = PLSRegression(n_components=2).fit(X, X[:, 0])
    path = root / "models" / "pls" / "1.0.0" / "model.json"
    path.parent.mkdir(parents=True)
    axis = [str(4000 - 100 * i) for i in range(30)]
    SerializationManager(SklearnSerializer()).save(pls, path, feature_names=axis)
    result = build_catalog(root)
    assert result.ok, result.problems
    inputs = result.catalog["models"][0]["versions"][0]["signature"]["inputs"]
    assert inputs == {"n_features": 30, "axis": {"first": 4000.0, "last": 1100.0}}
    assert any("pls: not in store.toml" in n for n in result.notes)


# --- problems ---------------------------------------------------------------------------


def test_problems_are_reported_and_nothing_is_written(
    store_dir: Path, models: Models, capsys: pytest.CaptureFixture[str]
) -> None:
    (store_dir / "models" / "clf" / "1.0.0" / "extra.json").write_text("{}")
    pickled = store_dir / "models" / "clf" / "0.9.0" / "model.pkl"
    pickled.parent.mkdir()
    pickled.write_bytes(b"not really a pickle")
    (store_dir / "models" / "Bad Name" / "1.0.0").mkdir(parents=True)
    code, out, err = run(["store", "index", str(store_dir)], capsys)
    assert code == 1
    assert "models/clf/1.0.0: needs exactly one model file, found 2" in err
    assert "pickle isn't allowed in a store" in err
    assert "models/Bad Name: model names are" in err
    assert "not written" in out
    assert not (store_dir / "openmodels-store.json").exists()


def test_unregistered_class_is_a_problem(store_dir: Path, models: Models) -> None:
    doc = json.loads(models.path_v2.read_text(encoding="utf-8"))
    doc["estimator_class"] = "MadeUpRegressor"
    del doc["metadata"]["fingerprint"]
    (store_dir / "models" / "clf" / "1.1.0" / "model.json").write_text(json.dumps(doc))
    result = build_catalog(store_dir)
    assert not result.ok
    assert any("MadeUpRegressor" in p for p in result.problems)


@pytest.mark.parametrize(
    "settings, message",
    [
        (None, "no store.toml"),
        ('description = "x"\n', 'name = "<store name>" is required'),
        (
            'name = "s"\ndescriptoin = "typo"\n',
            "unknown key in the top level: descriptoin",
        ),
        ('name = "s"\n[models.clf]\nlicence = "MIT"\n', "unknown key in [models.clf]"),
        (
            'name = "s"\n[models.ghost]\nlicense = "MIT"\n',
            "ghost: in store.toml but has no versions",
        ),
        ('name = "s"\nname2 = [\n', "store.toml:"),
    ],
)
def test_settings_problems(store_dir: Path, settings: Any, message: str) -> None:
    path = store_dir / "store.toml"
    if settings is None:
        path.unlink()
    else:
        path.write_text(settings, encoding="utf-8")
    result = build_catalog(store_dir)
    assert not result.ok
    assert any(message in p for p in result.problems), result.problems


def test_tag_to_a_missing_version_is_a_problem(store_dir: Path) -> None:
    settings = SETTINGS + 'tags = { latest = "3.0.0" }\n'
    (store_dir / "store.toml").write_text(settings, encoding="utf-8")
    result = build_catalog(store_dir)
    assert any("tag 'latest' points to '3.0.0'" in p for p in result.problems)


# --- check --------------------------------------------------------------------------------


def test_check_fails_on_an_edited_model_file(
    store_dir: Path, models: Models, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["store", "index", str(store_dir)], capsys)[0] == 0
    code, out, _ = run(["store", "index", "--check", str(store_dir)], capsys)
    assert code == 0 and "is up to date" in out

    # Replace 1.1.0 with another model, without regenerating the catalog.
    rng = np.random.default_rng(5)
    X = rng.normal(size=(30, 6))
    other = LogisticRegression(C=5.0).fit(X, (X[:, 2] > 0).astype(int))
    SerializationManager(SklearnSerializer()).save(
        other, store_dir / "models" / "clf" / "1.1.0" / "model.json"
    )
    before = (store_dir / "openmodels-store.json").read_bytes()
    code, out, _ = run(["store", "index", "--check", str(store_dir)], capsys)
    assert code == 1
    assert "out of date" in out and "changed: clf 1.1.0" in out
    assert (store_dir / "openmodels-store.json").read_bytes() == before  # not written

    assert run(["store", "index", str(store_dir)], capsys)[0] == 0
    assert run(["store", "index", "--check", str(store_dir)], capsys)[0] == 0


def test_check_fails_on_a_new_version_and_a_missing_catalog(
    store_dir: Path, models: Models, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(["store", "index", "--check", str(store_dir)], capsys)
    assert code == 1 and "new: clf 1.1.0" in out
    assert run(["store", "index", str(store_dir)], capsys)[0] == 0
    place(store_dir, "clf", "1.2.0", models.path_v1)
    code, out, _ = run(["store", "index", "--check", str(store_dir)], capsys)
    assert code == 1 and "new: clf 1.2.0" in out


def test_verify_reruns_the_rows(
    store_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["store", "index", "--verify", str(store_dir)], capsys)
    assert code == 0, err


# --- release assets -----------------------------------------------------------------------

ASSET = "https://github.com/acme/spectra-models/releases/download/clf-2.0.0/model.json"


def test_release_assets_are_downloaded_once(store_dir: Path, models: Models) -> None:
    settings = (
        SETTINGS + f'\n[[models.clf.assets]]\nversion = "2.0.0"\nurl = "{ASSET}"\n'
    )
    (store_dir / "store.toml").write_text(settings, encoding="utf-8")
    calls: List[str] = []

    def reader(url: str) -> bytes:
        calls.append(url)
        return models.path_v1.read_bytes()

    first = build_catalog(store_dir, asset_reader=reader)
    assert first.ok, first.problems
    entry = first.catalog["models"][0]["versions"][0]
    assert entry["version"] == "2.0.0" and entry["url"] == ASSET
    assert entry["fingerprint"]["value"] == openmodels.fingerprint(str(models.path_v1))
    second = build_catalog(store_dir, previous=first.catalog, asset_reader=reader)
    assert catalog_text(second.catalog) == catalog_text(first.catalog)
    assert calls == [ASSET]  # reused from the previous catalog
    build_catalog(
        store_dir, previous=first.catalog, asset_reader=reader, refresh_assets=True
    )
    assert calls == [ASSET, ASSET]


def test_asset_problems(store_dir: Path, models: Models) -> None:
    settings = SETTINGS + (
        '\n[[models.clf.assets]]\nversion = "1.0.0"\nurl = "' + ASSET + '"\n'
        '\n[[models.clf.assets]]\nversion = "3.0.0"\nurl = "http://example.com/m.json"\n'
        '\n[[models.clf.assets]]\nversion = "4.0.0"\nurl = "https://example.com/m.pkl"\n'
    )
    (store_dir / "store.toml").write_text(settings, encoding="utf-8")
    result = build_catalog(store_dir, asset_reader=lambda url: b"")
    text = "\n".join(result.problems)
    assert "clf 1.0.0: both a repository file and an asset" in text
    assert "an asset url must be https" in text
    assert "must end in .json, .yaml or .msgpack" in text


# --- from index to pull ---------------------------------------------------------------------


def test_an_indexed_store_can_be_pulled(
    store_dir: Path,
    models: Models,
    fake_github: FakeGitHub,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["store", "index", str(store_dir)], capsys)[0] == 0
    for path in store_dir.rglob("*"):
        if path.is_file() and path.name != "store.toml":
            fake_github.add(
                f"{RAW}/{path.relative_to(store_dir).as_posix()}", path.read_bytes()
            )
    code, out, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 0, err
    assert Path("clf-1.1.0.json").read_bytes() == models.path_v2.read_bytes()
    assert "Verified" in out


# --- tabular models -------------------------------------------------------------------------


def test_tabular_model_keeps_only_the_feature_count(tmp_path: Path) -> None:
    root = tmp_path / "store"
    root.mkdir()
    (root / "store.toml").write_text('name = "tabular"\n', encoding="utf-8")
    rng = np.random.default_rng(2)
    X = rng.normal(size=(30, 3))
    model = LogisticRegression().fit(X, (X[:, 0] > 0).astype(int))
    path = root / "models" / "soil-class" / "1.0.0" / "model.json"
    path.parent.mkdir(parents=True)
    columns = ["pH", "moisture", "clay"]  # as a DataFrame's columns would be recorded
    SerializationManager(SklearnSerializer()).save(model, path, feature_names=columns)
    result = build_catalog(root)
    assert result.ok, result.problems
    inputs = result.catalog["models"][0]["versions"][0]["signature"]["inputs"]
    assert inputs == {"n_features": 3}  # the column names stay in the file
    assert openmodels.signature(str(path))["inputs"]["feature_names"] == [
        "pH",
        "moisture",
        "clay",
    ]


@pytest.mark.parametrize(
    "names, axis",
    [
        (["4000", "3998", "3996"], {"first": 4000.0, "last": 3996.0}),  # wavenumbers
        (["400.5", "401.0", "401.5"], {"first": 400.5, "last": 401.5}),  # wavelengths
        (["pH", "moisture", "clay"], None),  # tabular columns
        (["1", "pH", "3"], None),  # numeric at the ends only
        (["1", "3", "2"], None),  # numbers, not in one direction
        (["5", "5", "6"], None),  # repeated value
        (["4000"], None),  # a single feature
        (["nan", "1", "2"], None),
        (None, None),
    ],
)
def test_numeric_axis(names: Any, axis: Any) -> None:
    from openmodels_hub.index import numeric_axis

    assert numeric_axis(names) == axis
