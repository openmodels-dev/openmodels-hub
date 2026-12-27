import io
import json
import os
import stat
import time
from pathlib import Path

import httpx
import pytest
from helpers import FakeHub
from openmodels import cli

from openmodels_hub import config, github, hub

URL = "https://openmodelshub.com"
Capture = pytest.CaptureFixture[str]


def login(monkeypatch: pytest.MonkeyPatch, key: str) -> int:
    monkeypatch.setattr("sys.stdin", io.StringIO(key + "\n"))
    code: int = cli.main(["login"])
    return code


def saved() -> object:
    path = config.credentials_path()
    return json.loads(path.read_text())["keys"] if path.exists() else None


def test_login_checks_and_saves_the_key(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    assert login(monkeypatch, " omh_alice ") == 0
    assert saved() == {URL: "omh_alice"}
    assert fake_hub.authorized() == [f"{URL}/v1/me"]
    output = capsys.readouterr()
    assert "Signed in to openmodelshub.com as alice." in output.out
    assert "omh_alice" not in output.out + output.err
    assert hub.find_key(URL) == "omh_alice"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_only_the_user_can_read_the_key(hub_home: Path) -> None:
    hub.save_key(URL, "omh_alice")
    assert stat.S_IMODE(config.credentials_path().stat().st_mode) == 0o600


def test_login_in_a_terminal_hides_the_key(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = []

    def getpass(prompt: str) -> str:
        prompts.append(prompt)
        return "omh_alice"

    terminal = io.StringIO()
    monkeypatch.setattr(terminal, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdin", terminal)
    monkeypatch.setattr("getpass.getpass", getpass)
    assert cli.main(["login"]) == 0
    assert f"{URL}/keys" in prompts[0]


def test_login_without_a_username_says_so(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    assert login(monkeypatch, "omh_new") == 0
    assert "Choose a username" in capsys.readouterr().out


def test_a_key_the_hub_refuses_is_not_saved(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    hub.save_key(URL, "omh_alice")
    assert login(monkeypatch, "omh_wrong") == 1
    error = capsys.readouterr().err
    assert "was revoked: run `openmodels login`" in error and "omh_wrong" not in error
    assert saved() == {URL: "omh_alice"}


@pytest.mark.parametrize("text", ["", "secret-thing", "omh_", "omh_a b", "omh_é"])
def test_something_else_is_never_sent_or_shown(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture, text: str
) -> None:
    assert login(monkeypatch, text) == 1
    error = capsys.readouterr().err
    assert "keys start with omh_" in error
    assert not text or text == "omh_" or text not in error
    assert fake_hub.requests == []


def test_logout(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    hub.save_key("https://other.example", "omh_other")
    login(monkeypatch, "omh_alice")
    assert cli.main(["logout"]) == 0
    assert f"revoke it at {URL}/keys" in capsys.readouterr().out
    assert saved() == {"https://other.example": "omh_other"}
    assert cli.main(["logout"]) == 0
    assert "weren't signed in" in capsys.readouterr().out
    hub.forget_key("https://other.example")
    assert not config.credentials_path().exists()


def test_the_environment_key_wins(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    hub.save_key(URL, "omh_alice")
    monkeypatch.setenv("OPENMODELS_HUB_TOKEN", "omh_ci")
    assert hub.find_key(URL) == "omh_ci"
    login(monkeypatch, "omh_alice")
    assert "is used instead" in capsys.readouterr().err
    cli.main(["logout"])
    assert "still set" in capsys.readouterr().err
    monkeypatch.setenv("OPENMODELS_HUB_TOKEN", "ghp_other")
    with pytest.raises(hub.HubError, match="OPENMODELS_HUB_TOKEN isn't") as caught:
        hub.find_key(URL)
    assert "ghp_other" not in str(caught.value)


def test_a_key_is_only_for_its_own_hub(
    hub_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeHub("http://localhost:8000")
    monkeypatch.setattr(github, "client_factory", fake.client)
    monkeypatch.setenv("OPENMODELS_HUB_URL", "http://localhost:8000/")
    assert login(monkeypatch, "omh_alice") == 0
    assert fake.urls() == ["http://localhost:8000/v1/me"]
    assert hub.find_key("http://localhost:8000") == "omh_alice"
    assert hub.find_key(URL) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://openmodelshub.com",
        "http://localhost.example.com",
        "openmodelshub.com",
        "ftp://openmodelshub.com",
        "https://user:pw@openmodelshub.com",
        "https://openmodelshub.com/v1",
        "https://openmodelshub.com:port",
        "https://[",
    ],
)
def test_addresses_that_are_refused(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("OPENMODELS_HUB_URL", url)
    with pytest.raises(hub.HubError, match="OPENMODELS_HUB_URL must"):
        hub.hub_url()


def test_redirects_are_not_followed(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    fake_hub.add(
        f"{URL}/v1/me", status=302, headers={"location": "https://evil.example/"}
    )
    assert login(monkeypatch, "omh_alice") == 1
    assert "redirects elsewhere" in capsys.readouterr().err
    assert fake_hub.urls() == [f"{URL}/v1/me"]
    assert saved() is None


@pytest.mark.parametrize(
    "status, body, message",
    [
        (502, b"<html>", "returned HTTP 502"),
        (500, b'{"error": "internal_error", "detail": "Sorry."}', "Sorry."),
        (200, b"<html>", "isn't the Hub's"),
        (200, b"[]", "isn't the Hub's"),
        (200, b"x" * (hub.MAX_ANSWER_BYTES + 1), "sent more than"),
    ],
)
def test_answers_that_make_no_sense(
    fake_hub: FakeHub, status: int, body: bytes, message: str
) -> None:
    fake_hub.add(f"{URL}/v1/me", body, status)
    with hub.Hub(URL, "omh_alice") as api:
        with pytest.raises(hub.TransferError, match=message):
            api.me()


def test_waiting_for_a_sleeping_hub(
    hub_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.3)
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(hub, "WAITING_AFTER", 0.05)
    monkeypatch.setattr(
        github,
        "client_factory",
        lambda: httpx.Client(transport=httpx.MockTransport(slow)),
    )
    with hub.Hub(URL) as api:
        with pytest.raises(hub.TransferError, match="can't reach openmodelshub.com"):
            api.me()
    assert capsys.readouterr().err == "Waiting for the Hub to wake up...\n"


def test_unreadable_credentials(hub_home: Path) -> None:
    config.write_atomic(config.credentials_path(), b"omh_alice")
    with pytest.raises(hub.HubError, match="delete it") as caught:
        hub.find_key(URL)
    assert "omh_alice" not in str(caught.value)
