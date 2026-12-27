import json
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import numpy as np
import pytest
from helpers import FakeGitHub, FakeHub, catalog_entry
from openmodels import SerializationManager, SklearnSerializer
from sklearn.linear_model import LogisticRegression

from openmodels_hub import github, store

RAW = "https://raw.githubusercontent.com/acme/spectra-models/HEAD"
API = "https://api.github.com/repos/acme/spectra-models"


@pytest.fixture
def hub_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty openmodels-hub home, no GitHub token, and the working folder in tmp."""
    home = tmp_path / "home"
    monkeypatch.setenv("OPENMODELS_HUB_HOME", str(home))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("OPENMODELS_HUB_TOKEN", raising=False)
    monkeypatch.delenv("OPENMODELS_HUB_URL", raising=False)
    monkeypatch.setattr(store, "github_token", lambda: None)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return home


@pytest.fixture
def fake_github(hub_home: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github, "client_factory", fake.client)
    return fake


@pytest.fixture
def fake_hub(hub_home: Path, monkeypatch: pytest.MonkeyPatch) -> FakeHub:
    fake = FakeHub()
    monkeypatch.setattr(github, "client_factory", fake.client)
    return fake


@pytest.fixture
def token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(store, "github_token", lambda: "secret-token")
    return "secret-token"


class Models:
    """Two versions of a classifier saved with verification rows, and the data."""

    def __init__(self, folder: Path) -> None:
        rng = np.random.default_rng(0)
        self.X = rng.normal(size=(40, 6))
        y = (self.X[:, 0] + self.X[:, 1] > 0).astype(int)
        manager = SerializationManager(SklearnSerializer())
        self.v1 = LogisticRegression(C=1.0).fit(self.X, y)
        self.v2 = LogisticRegression(C=0.1).fit(self.X, y)
        self.path_v1 = folder / "clf-1.0.0.json"
        self.path_v2 = folder / "clf-1.1.0.json"
        manager.save(self.v1, self.path_v1, verify=self.X[:4])
        manager.save(self.v2, self.path_v2, verify=self.X[:4])

    def catalog(
        self, url_v1: Optional[str] = None, url_v2: Optional[str] = None
    ) -> Dict[str, Any]:
        return {
            "schema": "openmodels-store/1",
            "name": "acme-spectra",
            "owner": {"name": "ACME Labs", "url": "https://github.com/acme"},
            "models": [
                {
                    "name": "clf",
                    "description": "Toy classifier for soil classes",
                    "keywords": ["soil"],
                    "tags": {"latest": "1.1.0", "stable": "1.0.0"},
                    "versions": [
                        catalog_entry(
                            self.path_v2,
                            "1.1.0",
                            url_v2 or "models/clf/1.1.0/model.json",
                        ),
                        catalog_entry(
                            self.path_v1,
                            "1.0.0",
                            url_v1 or "models/clf/1.0.0/model.json",
                        ),
                    ],
                }
            ],
        }


@pytest.fixture(scope="session")
def models(tmp_path_factory: pytest.TempPathFactory) -> Models:
    return Models(tmp_path_factory.mktemp("models"))


@pytest.fixture
def public_store(fake_github: FakeGitHub, models: Models) -> Iterator[FakeGitHub]:
    """github.com/acme/spectra-models, public, files in the repository."""
    fake_github.add(
        f"{RAW}/openmodels-store.json", json.dumps(models.catalog()).encode()
    )
    fake_github.add(f"{RAW}/models/clf/1.1.0/model.json", models.path_v2.read_bytes())
    fake_github.add(f"{RAW}/models/clf/1.0.0/model.json", models.path_v1.read_bytes())
    yield fake_github
