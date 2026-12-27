import json
from pathlib import Path

import pytest
from conftest import Models
from helpers import FakeHub
from openmodels import SerializationManager, SklearnSerializer, cli

from openmodels_hub import hub

URL = "https://openmodelshub.com"
Capture = pytest.CaptureFixture[str]


@pytest.fixture
def signed_in(fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch) -> FakeHub:
    monkeypatch.setenv("OPENMODELS_HUB_TOKEN", "omh_alice")
    return fake_hub


@pytest.fixture
def without_rows(models: Models, hub_home: Path) -> Path:
    path = Path("plain.json").resolve()
    SerializationManager(SklearnSerializer()).save(models.v1, path)
    return path


def push(*args: object) -> int:
    code: int = cli.main(["push", *map(str, args)])
    return code


def test_push_sends_the_exact_file(
    signed_in: FakeHub, models: Models, capsys: Capture
) -> None:
    assert push(models.path_v1, "alice/clf") == 0
    assert push(models.path_v2, "alice/clf") == 0
    assert push(models.path_v1, "alice/clf") == 0
    assert capsys.readouterr().out.splitlines() == [
        "Pushed alice/clf@1 (private).",
        "Pushed alice/clf@2 (private).",
        "The Hub already has this model, as alice/clf@1 (private).",
    ]
    assert signed_in.models["alice/clf"]["files"] == [
        models.path_v1.read_bytes(),
        models.path_v2.read_bytes(),
    ]
    sent = [r for r in signed_in.requests if r.method == "POST"]
    assert {str(r.url) for r in sent} == {f"{URL}/v1/models/alice/clf/versions"}
    assert {r.headers["authorization"] for r in sent} == {"Bearer omh_alice"}


def test_a_public_model(
    signed_in: FakeHub, without_rows: Path, capsys: Capture
) -> None:
    assert push(without_rows, "alice/clf", "--public", "--license", "MIT") == 0
    assert "Pushed alice/clf@1 (public)." in capsys.readouterr().out
    assert signed_in.models["alice/clf"]["license"] == "MIT"
    assert push(without_rows, "alice/clf") == 0  # no rows, so nothing to confirm
    assert push(without_rows, "alice/clf", "--license", "BSD-3-Clause") == 1
    assert "openmodels push: The model has others." in capsys.readouterr().err


def test_public_needs_a_license(
    signed_in: FakeHub, without_rows: Path, capsys: Capture
) -> None:
    assert push(without_rows, "alice/clf", "--public") == 2
    assert "--license MIT" in capsys.readouterr().err
    assert signed_in.requests == []


def test_data_is_not_published_without_asking(
    signed_in: FakeHub, models: Models, without_rows: Path, capsys: Capture
) -> None:
    public = ["alice/clf", "--public", "--license", "MIT"]
    assert push(models.path_v1, *public) == 1
    error = capsys.readouterr().err
    assert "stores 4 rows of data" in error and "Nothing was sent" in error
    assert signed_in.requests == []

    push(without_rows, *public)
    assert push(models.path_v1, "alice/clf") == 1  # it's public already
    assert len(signed_in.models["alice/clf"]["files"]) == 1
    assert push(models.path_v1, "alice/clf", "--yes") == 0
    assert len(signed_in.models["alice/clf"]["files"]) == 2


def test_warnings_from_the_hub_are_shown(
    signed_in: FakeHub, without_rows: Path, capsys: Capture
) -> None:
    answer = {"version": 1, "public": True, "warnings": ["Careful."]}
    url = f"{URL}/v1/models/alice/clf/versions"
    signed_in.add(url, json.dumps(answer).encode(), 201)
    assert push(without_rows, "alice/clf") == 0
    assert capsys.readouterr().err == "warning: Careful.\n"


def test_push_needs_signing_in(
    fake_hub: FakeHub, without_rows: Path, capsys: Capture
) -> None:
    assert push(without_rows, "alice/clf") == 1
    assert "openmodels login" in capsys.readouterr().err
    assert fake_hub.requests == []


def test_a_name_that_is_not_yours(
    signed_in: FakeHub, without_rows: Path, capsys: Capture
) -> None:
    assert push(without_rows, "eve/clf") == 1
    assert "There's no such model." in capsys.readouterr().err


def test_classes_unknown_here_are_left_to_the_hub(
    signed_in: FakeHub, without_rows: Path
) -> None:
    text = without_rows.read_text().replace("LogisticRegression", "SomePluginModel")
    without_rows.write_text(text)
    assert push(without_rows, "alice/clf") == 0


@pytest.mark.parametrize(
    "content, message",
    [
        (None, "missing.json"),
        (b"", "not an openmodels JSON file"),
        (b"estimator_class: PCA", "not an openmodels JSON file"),
        (b'{"a": 1}', "not an openmodels JSON file"),
        (b"\x80\x04", "not an openmodels JSON file"),
        (b" " * (hub.MAX_FILE_BYTES + 1), "up to 10MB"),
    ],
    ids=["missing", "empty", "yaml", "other-json", "pickle", "too-large"],
)
def test_files_that_are_never_sent(
    signed_in: FakeHub, capsys: Capture, content: bytes, message: str
) -> None:
    path = Path("missing.json")
    if content is not None:
        path.write_bytes(content)
    assert push(path, "alice/clf") == 1
    assert message in capsys.readouterr().err
    assert signed_in.requests == []


@pytest.mark.parametrize(
    "name, message",
    [
        ("gh:acme/spectra-models/clf", "store index"),
        ("gh:acme/spectra-models", "store index"),
        ("https://github.com/acme/spectra-models", "store index"),
        ("gitlab.com/acme/spectra-models/clf", "store index"),
        ("alice/clf@2", "numbers the versions"),
        ("alice/clf:latest", "numbers the versions"),
        ("clf", "<owner>/<name>"),
        ("alice/Clf", "isn't a valid model name"),
    ],
)
def test_names_that_are_refused(
    signed_in: FakeHub, without_rows: Path, capsys: Capture, name: str, message: str
) -> None:
    assert push(without_rows, name) == 2
    assert message in capsys.readouterr().err
    assert signed_in.requests == []
