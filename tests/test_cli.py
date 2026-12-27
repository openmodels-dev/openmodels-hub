import argparse
from importlib import metadata

import pytest

from openmodels import cli as openmodels_cli
from openmodels_hub.cli import register


def test_register_adds_the_commands() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    register(sub)
    assert {"login", "logout", "push", "store", "search", "pull"} <= set(sub.choices)


def test_entry_point_is_declared() -> None:
    # Needs the package installed (`poetry install`), which writes its entry points.
    names = {
        ep.name: ep.value
        for ep in metadata.entry_points(group=openmodels_cli.ENTRY_POINT_GROUP)
    }
    assert names.get("hub") == "openmodels_hub.cli:register"


def test_store_without_subcommand_prints_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = openmodels_cli.main(["store"])
    out = capsys.readouterr().out
    assert code == 2
    assert "add" in out and "list" in out and "update" in out


def test_store_list_when_empty(
    hub_home: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert openmodels_cli.main(["store", "list"]) == 0
    assert "No stores yet" in capsys.readouterr().out
