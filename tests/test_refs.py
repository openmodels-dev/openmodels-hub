import pytest

from openmodels_hub.errors import RefError
from openmodels_hub.refs import (
    Selector,
    StoreLocation,
    parse_model_name,
    parse_ref,
    parse_store,
)

FP = "88db831426f25d2e5e0a7e3b0f6c3b8a1c7f0d9e4b2a6c8d0e1f2a3b4c5d6e7f"
STORE = StoreLocation("github.com", ("acme", "spectra-models"))


@pytest.mark.parametrize(
    "text, selector",
    [
        ("gh:acme/spectra-models/soil-oc", Selector()),
        ("github.com/acme/spectra-models/soil-oc", Selector()),
        ("gh:acme/spectra-models/soil-oc:latest", Selector("tag", "latest")),
        ("gh:acme/spectra-models/soil-oc@1.2.0", Selector("version", "1.2.0")),
        (f"gh:acme/spectra-models/soil-oc@sha256:{FP}", Selector("fingerprint", FP)),
        ("github.com/acme/spectra-models/soil-oc:prod", Selector("tag", "prod")),
    ],
)
def test_store_references(text: str, selector: Selector) -> None:
    ref = parse_ref(text)
    assert ref.store == STORE
    assert ref.model == "soil-oc"
    assert ref.selector == selector
    assert not ref.is_hub


def test_shortcut_and_full_form_are_the_same_reference() -> None:
    short = parse_ref("gh:acme/spectra-models/soil-oc@1.2.0")
    full = parse_ref("github.com/acme/spectra-models/soil-oc@1.2.0")
    assert short == full
    assert str(short) == "github.com/acme/spectra-models/soil-oc@1.2.0"


@pytest.mark.parametrize(
    "text, owner, selector",
    [
        ("acme/ph-sensor", "acme", Selector()),
        ("acme/ph-sensor:prod", "acme", Selector("tag", "prod")),
        ("acme/ph-sensor@3", "acme", Selector("version", "3")),
    ],
)
def test_hub_references(text: str, owner: str, selector: Selector) -> None:
    ref = parse_ref(text)
    assert ref.is_hub
    assert (ref.owner, ref.model, ref.selector) == (owner, "ph-sensor", selector)
    assert str(ref) == text


def test_nested_repository_on_another_host() -> None:
    ref = parse_ref("gitlab.example.com/group/sub/repo/model:latest")
    assert ref.store == StoreLocation("gitlab.example.com", ("group", "sub", "repo"))
    assert ref.model == "model"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "soil-oc",  # no owner and no store
        "a/b/c",  # neither a Hub nor a store reference
        "gh:acme/soil-oc",  # a GitHub store needs owner/repo/model
        "github.com/acme/repo/extra/model",  # GitHub repositories are owner/repo
        "gl:group/repo/model",  # reserved, not supported yet
        "xx:acme/repo/model",  # unknown shortcut
        "gh:acme/spectra-models/Soil",  # model names are lowercase
        "gh:acme/spectra-models/soil@sha256:abc",  # short fingerprint
        "gh:acme/spectra-models/soil@",  # empty version
        "gh:acme/spectra-models/soil:",  # empty tag
        "gh:acme/../model/x",  # dot segments
        "acme/Name",
    ],
)
def test_invalid_references(text: str) -> None:
    with pytest.raises(RefError):
        parse_ref(text)


@pytest.mark.parametrize(
    "text",
    [
        "gh:acme/spectra-models",
        "github.com/acme/spectra-models",
        "https://github.com/acme/spectra-models",
        "https://github.com/acme/spectra-models.git",
        "github.com/acme/spectra-models/",
    ],
)
def test_store_locations(text: str) -> None:
    assert parse_store(text) == STORE
    assert parse_store(text).full == "github.com/acme/spectra-models"


@pytest.mark.parametrize(
    "text",
    [
        "acme/spectra-models",
        "http://github.com/acme/x",
        "gh:acme",
        "github.com/acme/a/b",
    ],
)
def test_invalid_store_locations(text: str) -> None:
    with pytest.raises(RefError):
        parse_store(text)


def test_model_name_for_store_option() -> None:
    assert parse_model_name("soil-oc:latest") == ("soil-oc", Selector("tag", "latest"))
    assert parse_model_name("soil-oc@1.2.0") == (
        "soil-oc",
        Selector("version", "1.2.0"),
    )
    with pytest.raises(RefError):
        parse_model_name("acme/soil-oc")
