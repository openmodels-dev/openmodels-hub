import json
from pathlib import Path

import numpy as np
import openmodels
import pytest
from conftest import API, RAW, Models
from helpers import FakeGitHub
from openmodels import cli as openmodels_cli

import openmodels_hub
from openmodels_hub import config
from openmodels_hub.config import StoreList


def run(argv: list, capsys: pytest.CaptureFixture[str]) -> tuple:
    code = openmodels_cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def cached_models(home: Path) -> list:
    folder = home / "cache" / "models" / "sha256"
    return sorted(p.name for p in folder.glob("*")) if folder.exists() else []


# --- public stores, no account ------------------------------------------------------------


def test_pull_latest_from_a_store_never_added(
    public_store: FakeGitHub,
    models: Models,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 0, err
    written = Path("clf-1.1.0.json")
    assert written.read_bytes() == models.path_v2.read_bytes()
    assert "published by ACME Labs (https://github.com/acme)" in out
    assert "github.com/acme/spectra-models/clf@1.1.0" in out
    assert "Verified: the model reproduces its 4 stored rows" in out
    # Recorded as `store add` would, under the catalog's name.
    assert "Added store github.com/acme/spectra-models as 'acme-spectra'" in err
    record = StoreList().find("acme-spectra")
    assert record.location == "github.com/acme/spectra-models"
    # Public: raw files, no token anywhere.
    assert f"{RAW}/openmodels-store.json" in public_store.urls()
    assert public_store.authorized() == []


def test_short_and_full_forms_pull_the_same_file_and_cache_once(
    public_store: FakeGitHub,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["pull", "gh:acme/spectra-models/clf@1.0.0"], capsys)[0] == 0
    downloads = public_store.urls().count(f"{RAW}/models/clf/1.0.0/model.json")
    code, out, _ = run(
        ["pull", "github.com/acme/spectra-models/clf@1.0.0", "-o", "again.json"],
        capsys,
    )
    assert code == 0
    assert "[cached]" in out
    assert public_store.urls().count(f"{RAW}/models/clf/1.0.0/model.json") == downloads
    assert Path("again.json").read_bytes() == Path("clf-1.0.0.json").read_bytes()
    assert len(cached_models(hub_home)) == 1


def test_selectors_tag_version_and_fingerprint(
    public_store: FakeGitHub,
    models: Models,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fp = openmodels.fingerprint(str(models.path_v1))
    for ref, out in [
        ("gh:acme/spectra-models/clf:stable", "a.json"),
        ("gh:acme/spectra-models/clf@1.0.0", "b.json"),
        (f"gh:acme/spectra-models/clf@sha256:{fp}", "c.json"),
    ]:
        code, _, err = run(["pull", ref, "-o", out], capsys)
        assert code == 0, err
        assert Path(out).read_bytes() == models.path_v1.read_bytes()


def test_pull_with_store_alias(
    public_store: FakeGitHub,
    models: Models,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(
        ["store", "add", "gh:acme/spectra-models", "--name", "acme"], capsys
    )
    assert code == 0
    assert "Added github.com/acme/spectra-models as 'acme': 1 models" in out
    code, _, err = run(["pull", "clf@1.0.0", "--store", "acme"], capsys)
    assert code == 0, err
    assert Path("clf-1.0.0.json").read_bytes() == models.path_v1.read_bytes()


def test_missing_tag_lists_what_exists(
    public_store: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["pull", "gh:acme/spectra-models/clf:beta"], capsys)
    assert code == 1
    assert "no tag 'beta'" in err and "latest, stable" in err and "1.1.0, 1.0.0" in err


def test_output_file_is_not_overwritten_without_force(
    public_store: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("clf-1.1.0.json").write_text("mine")
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 1 and "--force" in err
    assert Path("clf-1.1.0.json").read_text() == "mine"
    assert run(["pull", "gh:acme/spectra-models/clf", "--force"], capsys)[0] == 0


# --- refused files ------------------------------------------------------------------------


def _serve_v2(fake: FakeGitHub, models: Models, body: bytes, size: int = 0) -> None:
    catalog = models.catalog()
    if size:
        catalog["models"][0]["versions"][0]["size"] = size
    fake.add(f"{RAW}/openmodels-store.json", json.dumps(catalog).encode())
    fake.add(f"{RAW}/models/clf/1.1.0/model.json", body)


def test_bytes_not_matching_the_fingerprint_are_refused_and_not_cached(
    fake_github: FakeGitHub,
    models: Models,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original = models.path_v2.read_text(encoding="utf-8")
    doc = json.loads(original)
    doc["params"]["C"] = 0.2  # same length as 0.1: a change only the fingerprint sees
    tampered = json.dumps(doc, separators=(",", ":")).encode()
    _serve_v2(fake_github, models, tampered, size=len(tampered))
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 1
    assert "doesn't match the catalog's" in err
    assert cached_models(hub_home) == []
    assert not Path("clf-1.1.0.json").exists()


@pytest.mark.parametrize("chunked", [False, True])
def test_download_larger_than_the_catalog_size_is_stopped(
    fake_github: FakeGitHub,
    models: Models,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
    chunked: bool,
) -> None:
    # With Content-Length it stops before reading; without, after the 100th byte.
    _serve_v2(fake_github, models, models.path_v2.read_bytes(), size=100)
    if chunked:
        fake_github.chunked.add(f"{RAW}/models/clf/1.1.0/model.json")
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 1
    assert "more than the 100" in err
    assert cached_models(hub_home) == []


def test_unregistered_class_is_refused_before_anything_is_built(
    fake_github: FakeGitHub,
    models: Models,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = json.loads(models.path_v2.read_text(encoding="utf-8"))
    doc["estimator_class"] = "MadeUpRegressor"
    del doc["metadata"]["fingerprint"]
    body = json.dumps(doc).encode()
    catalog = models.catalog()
    entry = catalog["models"][0]["versions"][0]
    entry["size"] = len(body)
    entry["fingerprint"]["value"] = openmodels.fingerprint(body, format_name="json")
    fake_github.add(f"{RAW}/openmodels-store.json", json.dumps(catalog).encode())
    fake_github.add(f"{RAW}/models/clf/1.1.0/model.json", body)

    def no_build(*args: object, **kwargs: object) -> None:
        raise AssertionError("a model was built from a refused file")

    monkeypatch.setattr(openmodels.SerializationManager, "load", no_build)
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 1
    assert "refused before loading" in err and "MadeUpRegressor" in err
    assert cached_models(hub_home) == []


def test_damaged_cache_entry_is_downloaded_again(
    public_store: FakeGitHub,
    models: Models,
    hub_home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["pull", "gh:acme/spectra-models/clf@1.0.0"], capsys)[0] == 0
    fp = openmodels.fingerprint(str(models.path_v1))
    config.model_cache_path(fp, "json").write_bytes(b"{}")
    code, out, err = run(
        ["pull", "gh:acme/spectra-models/clf@1.0.0", "-o", "x.json"], capsys
    )
    assert code == 0, err
    assert "[cached]" not in out
    assert Path("x.json").read_bytes() == models.path_v1.read_bytes()


def test_invalid_catalog_is_refused(
    fake_github: FakeGitHub, models: Models, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog = models.catalog()
    catalog["models"].append(catalog["models"][0])
    fake_github.add(f"{RAW}/openmodels-store.json", json.dumps(catalog).encode())
    code, _, err = run(["store", "add", "gh:acme/spectra-models"], capsys)
    assert code == 1
    assert "model 'clf' is listed more than once" in err


def test_hub_references_are_not_supported_yet(
    fake_github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["pull", "acme/soil-oc:prod"], capsys)
    assert code == 1
    assert "Hub references aren't supported yet" in err
    assert fake_github.requests == []


def test_bad_reference_is_a_usage_error(
    fake_github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["pull", "gh:acme/spectra-models/Soil"], capsys)
    assert code == 2
    assert "isn't a valid model name" in err


# --- private stores and the token ---------------------------------------------------------

ASSET_URL = (
    "https://github.com/acme/spectra-models/releases/download/clf-1.1.0/model.json"
)
SIGNED = "https://release-assets.githubusercontent.com/signed/clf?sig=abc"


def test_private_store_reads_through_the_api_with_the_token(
    fake_github: FakeGitHub,
    models: Models,
    token: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    catalog = models.catalog(url_v2=ASSET_URL)
    fake_github.add(
        f"{API}/contents/openmodels-store.json", json.dumps(catalog).encode()
    )
    fake_github.add(
        f"{API}/contents/models/clf/1.0.0/model.json", models.path_v1.read_bytes()
    )
    fake_github.add_json(
        f"{API}/releases/tags/clf-1.1.0",
        {"assets": [{"name": "model.json", "url": f"{API}/releases/assets/7"}]},
    )
    fake_github.add(
        f"{API}/releases/assets/7", status=302, headers={"location": SIGNED}
    )
    fake_github.add(SIGNED, models.path_v2.read_bytes())

    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)  # release asset
    assert code == 0, err
    assert Path("clf-1.1.0.json").read_bytes() == models.path_v2.read_bytes()
    code, _, err = run(
        ["pull", "gh:acme/spectra-models/clf@1.0.0"], capsys
    )  # repo file
    assert code == 0, err
    assert Path("clf-1.0.0.json").read_bytes() == models.path_v1.read_bytes()

    # The token went to api.github.com only, never past the redirect to the signed URL.
    assert fake_github.authorized()
    assert all(
        u.startswith("https://api.github.com/") for u in fake_github.authorized()
    )
    assert SIGNED in fake_github.urls() and SIGNED not in fake_github.authorized()
    for request in fake_github.requests:
        if "authorization" in request.headers:
            assert request.headers["authorization"] == f"Bearer {token}"


def test_token_is_never_sent_to_other_hosts(
    fake_github: FakeGitHub,
    models: Models,
    token: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    elsewhere = "https://downloads.example.org/clf/1.1.0/model.json"
    catalog = models.catalog(url_v2=elsewhere)
    fake_github.add(
        f"{API}/contents/openmodels-store.json", json.dumps(catalog).encode()
    )
    fake_github.add(elsewhere, models.path_v2.read_bytes())
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 0, err
    assert elsewhere in fake_github.urls()
    assert elsewhere not in fake_github.authorized()


def test_public_store_still_reads_when_the_token_cannot_see_it(
    public_store: FakeGitHub, token: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # The API answers 404 (no route): the client falls back to raw, without the token.
    code, _, err = run(["pull", "gh:acme/spectra-models/clf"], capsys)
    assert code == 0, err
    assert f"{RAW}/openmodels-store.json" in public_store.urls()
    assert all(
        u.startswith("https://api.github.com/") for u in public_store.authorized()
    )


def test_private_store_without_token_says_how_to_add_one(
    fake_github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["store", "add", "gh:acme/spectra-models"], capsys)
    assert code == 1
    assert "set GITHUB_TOKEN or log in with `gh auth login`" in err


# --- store commands, search and load() ----------------------------------------------------


def test_store_list_update_and_remove(
    public_store: FakeGitHub, hub_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        run(["store", "add", "https://github.com/acme/spectra-models"], capsys)[0] == 0
    )
    code, out, _ = run(["store", "list"], capsys)
    assert code == 0
    assert "acme-spectra" in out and "github.com/acme/spectra-models" in out
    assert "ACME Labs" in out
    code, out, _ = run(["store", "update"], capsys)
    assert code == 0 and "1 models" in out
    code, out, _ = run(["store", "remove", "acme-spectra"], capsys)
    assert code == 0
    assert StoreList().records == []
    assert run(["store", "remove", "acme-spectra"], capsys)[0] == 1


def test_search(public_store: FakeGitHub, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["store", "add", "gh:acme/spectra-models"], capsys)[0] == 0
    code, out, _ = run(["search", "soil", "--json"], capsys)
    found = json.loads(out)
    assert code == 0
    assert found == [
        {
            "reference": "github.com/acme/spectra-models/clf",
            "store": "acme-spectra",
            "version": "1.1.0",
            "task": "classification",
            "description": "Toy classifier for soil classes",
        }
    ]
    assert (
        json.loads(run(["search", "--task", "regression", "--json"], capsys)[1]) == []
    )
    assert json.loads(run(["search", "nothing-like-it", "--json"], capsys)[1]) == []


def test_load_returns_the_model(public_store: FakeGitHub, models: Models) -> None:
    model = openmodels_hub.load("gh:acme/spectra-models/clf@1.0.0")
    np.testing.assert_array_equal(model.predict(models.X), models.v1.predict(models.X))
    again = openmodels_hub.load("clf:latest", store="acme-spectra")
    np.testing.assert_array_equal(again.predict(models.X), models.v2.predict(models.X))
