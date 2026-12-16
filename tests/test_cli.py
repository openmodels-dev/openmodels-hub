import argparse
from importlib import metadata

import pytest

from openmodels import cli as openmodels_cli
from openmodels_hub.cli import register


def test_register_adds_store_command() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    register(sub)
    assert "store" in sub.choices


def test_entry_point_is_declared() -> None:
    # Needs the package installed (`poetry install`), which writes its entry points.
    names = {
        ep.name: ep.value
        for ep in metadata.entry_points(group=openmodels_cli.ENTRY_POINT_GROUP)
    }
    assert names.get("hub") == "openmodels_hub.cli:register"


def test_openmodels_command_runs_store(capsys: pytest.CaptureFixture[str]) -> None:
    code = openmodels_cli.main(["store"])
    out = capsys.readouterr().out
    assert code == 2
    assert "not implemented yet" in out
