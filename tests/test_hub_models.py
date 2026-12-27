"""`pull` and `load` with models on the Hub."""

import json
from pathlib import Path
from typing import Any, Tuple

import httpx
import numpy as np
import openmodels
import pytest
from conftest import Models
from helpers import FakeHub
from openmodels import cli

import openmodels_hub
from openmodels_hub import config, github, store

URL = "https://openmodelshub.com"
CLF = f"{URL}/v1/models/alice/clf"
Capture = pytest.CaptureFixture[str]


@pytest.fixture
def with_clf(fake_hub: FakeHub, models: Models) -> FakeHub:
    """alice/clf, public, with two versions."""
    files = [models.path_v1.read_bytes(), models.path_v2.read_bytes()]
    fake_hub.models["alice/clf"] = {"public": True, "license": "MIT", "files": files}
    return fake_hub


def pull(capsys: Capture, *args: str) -> Tuple[int, str, str]:
    code = cli.main(["pull", *args])
    output = capsys.readouterr()
    return code, output.out, output.err


def disconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    transport = httpx.MockTransport(fail)
    monkeypatch.setattr(
        github, "client_factory", lambda: httpx.Client(transport=transport)
    )


def test_pull_the_latest_version(
    with_clf: FakeHub, models: Models, capsys: Capture
) -> None:
    code, out, _ = pull(capsys, "alice/clf")
    assert code == 0
    assert Path("clf-2.json").read_bytes() == models.path_v2.read_bytes()
    assert "From openmodelshub.com\n" in out
    assert "alice/clf@2 (sha256:" in out and "-> clf-2.json" in out
    assert "reproduces its 4 stored rows" in out
    assert with_clf.urls() == [f"{CLF}/versions/latest", f"{CLF}/versions/2/file"]
    assert with_clf.authorized() == []  # it's public, and there's no key


def test_load_each_kind_of_reference(with_clf: FakeHub, models: Models) -> None:
    pin = openmodels.fingerprint(str(models.path_v1))
    expected = {
        "alice/clf": models.v2,
        "alice/clf:latest": models.v2,
        "alice/clf@1": models.v1,
        f"alice/clf@sha256:{pin}": models.v1,
    }
    for ref, model in expected.items():
        loaded = openmodels_hub.load(ref)
        np.testing.assert_allclose(
            loaded.predict_proba(models.X), model.predict_proba(models.X)
        )


def test_a_file_in_the_cache_is_not_downloaded_again(
    with_clf: FakeHub, capsys: Capture
) -> None:
    pull(capsys, "alice/clf")
    code, out, _ = pull(capsys, "alice/clf", "--force")
    assert code == 0 and "[cached]" in out
    assert with_clf.urls().count(f"{CLF}/versions/2/file") == 1


def test_a_private_model(
    with_clf: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    with_clf.models["alice/clf"]["public"] = False
    code, _, err = pull(capsys, "alice/clf")
    assert code == 1
    assert "no such model: if it's private, run `openmodels login` first" in err
    monkeypatch.setenv("OPENMODELS_HUB_TOKEN", "omh_alice")
    assert pull(capsys, "alice/clf")[0] == 0
    code, _, err = pull(capsys, "alice/other")
    assert code == 1 and "login" not in err


def test_the_github_token_never_goes_to_the_hub(
    with_clf: FakeHub, token: str, capsys: Capture
) -> None:
    assert pull(capsys, "alice/clf")[0] == 0
    assert with_clf.authorized() == []


def test_the_hub_key_never_goes_to_github(
    with_clf: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    monkeypatch.setenv("OPENMODELS_HUB_TOKEN", "omh_alice")
    assert pull(capsys, "gh:acme/spectra-models/clf")[0] == 1
    assert with_clf.requests and with_clf.authorized() == []


@pytest.mark.parametrize(
    "ref", ["alice/clf:prod", "alice/clf@1.0", "alice/clf@0", "alice/clf@v1"]
)
def test_references_the_hub_does_not_have(
    with_clf: FakeHub, capsys: Capture, ref: str
) -> None:
    code, _, err = pull(capsys, ref)
    assert code == 2
    assert "versions are numbers, such as @3" in err
    assert with_clf.requests == []


def test_a_missing_version(with_clf: FakeHub, capsys: Capture) -> None:
    code, _, err = pull(capsys, "alice/clf@9")
    assert code == 1 and "no such version" in err


@pytest.mark.parametrize("change", ["cut", "edited", "longer"])
def test_a_file_changed_on_the_way_is_refused(
    with_clf: FakeHub, capsys: Capture, change: str
) -> None:
    def edit(file: bytes) -> bytes:
        document = json.loads(file)
        document["params"]["C"] = 0.2  # 0.1, with the same length
        edited = file.replace(b'"C": 0.1', b'"C": 0.2')
        assert edited != file and json.loads(edited) == document
        return edited

    with_clf.damage = {
        "cut": lambda file: file[:-1],
        "edited": edit,
        "longer": lambda file: file + b" ",
    }[change]
    code, _, err = pull(capsys, "alice/clf")
    assert code == 1
    if change != "longer":
        assert "refused" in err
    assert not Path("clf-2.json").exists()
    assert not list(config.cache_dir().rglob("*.json"))


@pytest.mark.parametrize(
    "ref, answer",
    [
        ("@1", {"number": 2}),
        ("@sha256:" + "0" * 64, {}),
        ("", {"fingerprint": "../../evil"}),
        ("", {"size": "big"}),
        ("", {"number": None}),
    ],
)
def test_answers_that_do_not_fit_the_question(
    with_clf: FakeHub, models: Models, capsys: Capture, ref: str, answer: Any
) -> None:
    good = {
        "number": 2,
        "size": models.path_v2.stat().st_size,
        "fingerprint": openmodels.fingerprint(str(models.path_v2)),
    }
    asked = ref.removeprefix("@") or "latest"
    with_clf.add_json(f"{CLF}/versions/{asked}", {**good, **answer})
    code, _, err = pull(capsys, f"alice/clf{ref}")
    assert code == 1
    assert "sent another version" in err or "isn't the Hub's" in err
    assert len(with_clf.requests) == 1


def test_the_size_limit(
    with_clf: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    monkeypatch.setenv("OPENMODELS_HUB_MAX_BYTES", "100")
    code, _, err = pull(capsys, "alice/clf")
    assert code == 1 and "over the 100 allowed" in err
    assert len(with_clf.requests) == 1


def test_without_network_only_a_fingerprint_works(
    with_clf: FakeHub, models: Models, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    pin = openmodels.fingerprint(str(models.path_v2))
    pinned = f"alice/clf@sha256:{pin}"
    pull(capsys, "alice/clf")
    disconnect(monkeypatch)
    code, out, err = pull(capsys, pinned)
    assert code == 0
    assert "Using the file in the cache" in err and "[cached]" in out
    assert Path(f"clf-{pin[:12]}.json").read_bytes() == models.path_v2.read_bytes()
    assert openmodels_hub.load(pinned).C == models.v2.C
    code, _, err = pull(capsys, "alice/clf@2")
    assert code == 1 and "can't reach openmodelshub.com" in err

    config.model_cache_path(pin, "json").write_bytes(b"{}")
    code, _, err = pull(capsys, pinned, "--force")
    assert code == 1 and "cache is damaged" in err


def test_a_damaged_cache_is_replaced(
    with_clf: FakeHub, models: Models, capsys: Capture
) -> None:
    pull(capsys, "alice/clf")
    pin = openmodels.fingerprint(str(models.path_v2))
    config.model_cache_path(pin, "json").write_bytes(b"{}")
    assert pull(capsys, "alice/clf", "--force")[0] == 0
    assert Path("clf-2.json").read_bytes() == models.path_v2.read_bytes()


def test_the_fetched_file_says_where_it_came_from(with_clf: FakeHub) -> None:
    with store.Stores() as stores:
        fetched = stores.fetch(openmodels_hub.refs.parse_ref("alice/clf@1"))
    assert (fetched.reference, fetched.location) == ("alice/clf@1", "openmodelshub.com")
    assert fetched.record is None
