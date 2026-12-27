"""Commands added to the ``openmodels`` command line.

``openmodels`` calls :func:`register` through the ``openmodels.cli`` entry-point group with its
argparse subparsers object. Each command sets ``func``, which takes the parsed arguments and
returns an exit code.
"""

import argparse
import importlib
import json
import os
import shutil
import sys
import warnings
from inspect import isclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .errors import HubError, NotFoundError, RefError
from .refs import ModelRef, parse_model_name, parse_ref

OK, FAILED, USAGE = 0, 1, 2


def register(subparsers: Any) -> None:
    """Add the ``login``, ``logout``, ``push``, ``store``, ``search`` and ``pull`` commands."""
    _register_login(subparsers)
    _register_push(subparsers)
    _register_store(subparsers)
    _register_search(subparsers)
    _register_pull(subparsers)


# --- helpers --------------------------------------------------------------------------------


def _run(command: str, body: Callable[[argparse.Namespace], int]) -> Callable[..., int]:
    """Print openmodels-hub errors as one line, with exit code 2 for bad references."""

    def run(args: argparse.Namespace) -> int:
        try:
            return body(args)
        except RefError as e:
            print(f"openmodels {command}: {e}", file=sys.stderr)
            return USAGE
        except HubError as e:
            print(f"openmodels {command}: {e}", file=sys.stderr)
            return FAILED

    return run


def _stores() -> Any:
    from .store import Stores

    return Stores()


def _print_notices(stores: Any) -> None:
    for notice in stores.notices:
        print(notice, file=sys.stderr)


def _owner(record: Any) -> str:
    owner = record.owner or {}
    name = owner.get("name") or "-"
    return f"{name} ({owner['url']})" if owner.get("url") else str(name)


def _serializer(specs: Optional[List[str]], plugins: bool) -> Any:
    """A serializer with ``--estimators module:attr`` classes registered."""
    from openmodels import SklearnSerializer

    custom: List[Any] = []
    for spec in specs or []:
        module_name, _, attr = spec.partition(":")
        if not module_name or not attr:
            raise RefError(f"--estimators {spec!r}: use module:attribute")
        try:
            value = getattr(importlib.import_module(module_name), attr)
        except (ImportError, AttributeError) as e:
            raise RefError(f"--estimators {spec!r}: {e}") from e
        if callable(value) and not isclass(value):
            value = value()
        if isinstance(value, dict):
            value = list(value.items())
        if not isinstance(value, (list, tuple)):
            raise RefError(
                f"--estimators {spec!r}: expected a list of (name, class) pairs, a dict, "
                "or a function returning one"
            )
        custom.extend(value)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return SklearnSerializer(
            custom_estimators=custom or None, discover_plugins=plugins
        )


def _table(header: List[str], rows: List[List[str]]) -> None:
    widths = [max(len(str(c)) for c in col) for col in zip(header, *rows)]
    for row in [header, *rows]:
        print("  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())


# --- login ----------------------------------------------------------------------------------


def _register_login(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "login",
        help="sign in to the openmodels Hub with a key (openmodels-hub)",
        description=(
            "Asks for a key created on the Hub, checks it and saves it for the next commands. "
            "In CI, set OPENMODELS_HUB_TOKEN instead."
        ),
    )
    p.set_defaults(func=_run("login", _cmd_login))

    p = subparsers.add_parser(
        "logout", help="delete the key saved by login (openmodels-hub)"
    )
    p.set_defaults(func=_run("logout", _cmd_logout))


def _read_key(url: str) -> str:
    """Ask for the key without showing it, or read it from a file or pipe."""
    if not sys.stdin.isatty():
        return sys.stdin.readline()
    from getpass import getpass

    try:
        return getpass(f"Create a key at {url}/keys and paste it here (hidden): ")
    except (EOFError, KeyboardInterrupt):
        raise HubError("cancelled") from None


def _cmd_login(args: argparse.Namespace) -> int:
    from . import hub

    url = hub.hub_url()
    key = hub.check_key(_read_key(url))
    with hub.Hub(url, key) as api:
        username = api.me().get("username")
        name = api.name
    hub.save_key(url, key)
    if username:
        print(f"Signed in to {name} as {username}.")
    else:
        print(f"Signed in to {name}. Choose a username there before you push a model.")
    if os.environ.get(hub.KEY_VARIABLE, "").strip():
        print(
            f"{hub.KEY_VARIABLE} is set, and is used instead of this key.",
            file=sys.stderr,
        )
    return OK


def _cmd_logout(args: argparse.Namespace) -> int:
    from . import hub

    url = hub.hub_url()
    if hub.forget_key(url):
        print(
            f"Deleted the key from this computer. To stop it working, revoke it at {url}/keys."
        )
    else:
        print("You weren't signed in.")
    if os.environ.get(hub.KEY_VARIABLE, "").strip():
        print(f"{hub.KEY_VARIABLE} is still set, and is still used.", file=sys.stderr)
    return OK


# --- push -----------------------------------------------------------------------------------


def _register_push(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "push",
        help="send a model file to the openmodels Hub (openmodels-hub)",
        description=(
            "Sends an openmodels JSON file to the Hub as the next version of OWNER/NAME: 1, 2, "
            "3... OWNER is you or an organization you belong to. The first push creates the "
            "model, which only you or the organization can see unless you add --public."
        ),
    )
    p.add_argument("file", help="the model file, saved with openmodels as JSON")
    p.add_argument("name", metavar="OWNER/NAME", help="the model on the Hub")
    p.add_argument(
        "--public",
        action="store_true",
        help="let anyone see and download the new model; needs --license",
    )
    p.add_argument(
        "--license",
        help="the new model's license: an SPDX id such as MIT, or proprietary",
    )
    p.add_argument(
        "--yes",
        action="store_true",
        help="publish the rows of data stored in the file, if it has any",
    )
    p.set_defaults(func=_run("push", _cmd_push))


def _hub_name(text: str) -> Tuple[str, str]:
    """The owner and name of the Hub model to push to."""
    github_forms = ("gh:", "github.com/", "https://github.com/")
    ref = None if text.startswith(github_forms) else parse_ref(text)
    if ref is None or ref.owner is None:
        raise RefError(
            "push sends models to the Hub, as OWNER/NAME. To publish in a GitHub store, copy "
            "the file to models/<name>/<version>/ in its repository, run `openmodels store "
            "index`, then commit and push with git"
        )
    if ref.selector.kind is not None:
        raise RefError(f"{text!r}: give only OWNER/NAME; the Hub numbers the versions")
    return ref.owner, ref.model


def _read_for_push(path: Path) -> Tuple[bytes, int]:
    """The file and how many rows of data it stores. Reads it without loading the model."""
    import openmodels

    from .hub import MAX_FILE_BYTES

    try:
        with path.open("rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
    except OSError as e:
        raise HubError(f"{path}: {e.strerror or e}") from e
    if len(data) > MAX_FILE_BYTES:
        raise HubError(f"{path}: the Hub takes files of up to 10MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            report = openmodels.inspect(data, format_name="json").to_dict()
    except Exception as e:
        raise HubError(f"{path}: not an openmodels JSON file ({e})") from e
    if report["tree"] is None:  # some other JSON, which could be private
        raise HubError(f"{path}: not an openmodels JSON file (it holds no model)")
    # The Hub decides about the rest: it knows classes that may not be registered here.
    return data, (report["verification"] or {}).get("rows", 0)


def _cmd_push(args: argparse.Namespace) -> int:
    from . import hub

    owner, name = _hub_name(args.name)
    if args.public and args.license is None:
        raise RefError("--public needs --license, such as --license MIT")
    data, rows = _read_for_push(Path(args.file))
    url = hub.hub_url()
    key = hub.find_key(url)
    if key is None:
        raise HubError("sign in first with `openmodels login`")
    with hub.Hub(url, key) as api:
        if rows and not args.yes and (args.public or _is_public(api, owner, name)):
            raise HubError(
                f"{args.file} stores {rows} rows of data, to check its predictions, and anyone "
                f"could download them with {owner}/{name}. Nothing was sent. Add --yes to "
                "publish them, or save the file without verify="
            )
        created, pushed = api.push(owner, name, data, args.public, args.license)
    for warning in pushed.get("warnings", []):
        print(f"warning: {warning}", file=sys.stderr)
    reference = f"{owner}/{name}@{pushed['version']}"
    visibility = "public" if pushed["public"] else "private"
    if created:
        print(f"Pushed {reference} ({visibility}).")
    else:
        print(f"The Hub already has this model, as {reference} ({visibility}).")
    return OK


def _is_public(api: Any, owner: str, name: str) -> bool:
    try:
        return bool(api.model(owner, name)["public"])
    except NotFoundError:
        return False  # new, so private


# --- store ----------------------------------------------------------------------------------


def _register_store(subparsers: Any) -> None:
    store = subparsers.add_parser(
        "store",
        help="add and manage model stores (openmodels-hub)",
        description=(
            "Model stores are repositories with an openmodels-store.json catalog. Name one "
            "by host and repository: gh:owner/repo or github.com/owner/repo."
        ),
    )
    sub = store.add_subparsers(dest="store_command", metavar="COMMAND")
    store.set_defaults(func=lambda args: (store.print_help(), USAGE)[1])

    p = sub.add_parser("add", help="add a store (or refresh one already added)")
    p.add_argument("location", help="gh:owner/repo, github.com/owner/repo or its URL")
    p.add_argument(
        "--name", help="short alias for --store (default: the catalog's name)"
    )
    p.add_argument(
        "--ref", help="branch, tag or commit to read (default: the default branch)"
    )
    p.set_defaults(func=_run("store add", _cmd_store_add))

    p = sub.add_parser("list", help="list the stores you added")
    p.add_argument("--json", action="store_true", help="print as JSON")
    p.set_defaults(func=_run("store list", _cmd_store_list))

    p = sub.add_parser("remove", help="forget a store and its cached catalog")
    p.add_argument("store", help="alias or location")
    p.set_defaults(func=_run("store remove", _cmd_store_remove))

    p = sub.add_parser("update", help="download the catalogs again")
    p.add_argument("store", nargs="?", help="alias or location (default: all)")
    p.set_defaults(func=_run("store update", _cmd_store_update))

    p = sub.add_parser(
        "index",
        help="build the catalog of a store you publish",
        description=(
            "Write openmodels-store.json from store.toml and the files in "
            "models/<name>/<version>/ (and release assets listed in store.toml). With "
            "--check, write nothing and fail if the catalog is out of date or a file has "
            "problems."
        ),
    )
    p.add_argument(
        "dir", nargs="?", default=".", help="the store's folder (default: .)"
    )
    p.add_argument("--check", action="store_true", help="only check; write nothing")
    p.add_argument(
        "--verify",
        action="store_true",
        help="load each model and rerun its verification rows",
    )
    p.add_argument(
        "--refresh-assets",
        action="store_true",
        help="download release assets again even if their entry is unchanged",
    )
    p.add_argument(
        "--estimators",
        action="append",
        metavar="MODULE:ATTR",
        help="register third-party estimator classes (repeatable)",
    )
    p.add_argument(
        "--no-plugins",
        action="store_true",
        help="don't use installed estimator plugins",
    )
    p.set_defaults(func=_run("store index", _cmd_store_index))


def _cmd_store_add(args: argparse.Namespace) -> int:
    with _stores() as stores:
        record, catalog = stores.add(args.location, alias=args.name, ref=args.ref)
    print(
        f"Added {record.location}"
        + (f" as {record.alias!r}" if record.alias else "")
        + f": {len(catalog['models'])} models, published by {_owner(record)}."
    )
    if record.alias is None:
        print(
            f"The catalog's name {catalog['name']!r} is taken by another store; "
            "use the location, or add it again with --name.",
            file=sys.stderr,
        )
    return OK


def _cmd_store_list(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from .config import StoreList
    from .store import parse_cached

    records = StoreList().records
    if args.json:
        print(json.dumps([asdict(r) for r in records], indent=2, ensure_ascii=False))
        return OK
    if not records:
        print("No stores yet: `openmodels store add gh:owner/repo` adds one.")
        return OK
    rows = []
    for r in records:
        catalog = parse_cached(r)
        models = str(len(catalog.get("models", []))) if catalog else "?"
        rows.append([r.alias or "-", r.location, r.ref or "-", models, _owner(r)])
    _table(["ALIAS", "LOCATION", "REF", "MODELS", "OWNER"], rows)
    return OK


def _cmd_store_remove(args: argparse.Namespace) -> int:
    with _stores() as stores:
        record = stores.list.find(args.store)
        stores.remove(record)
    print(f"Removed {record.location}.")
    return OK


def _cmd_store_update(args: argparse.Namespace) -> int:
    failed = 0
    with _stores() as stores:
        records = (
            [stores.list.find(args.store)] if args.store else list(stores.list.records)
        )
        if not records:
            print("No stores to update.")
        for record in records:
            try:
                catalog = stores.update(record)
                print(f"{record.location}: {len(catalog['models'])} models")
            except HubError as e:
                failed += 1
                print(f"{record.location}: {e}", file=sys.stderr)
    return FAILED if failed else OK


class _AssetReader:
    """Downloads release assets for `store index`, opening the network only if needed."""

    def __init__(self) -> None:
        self.fetcher: Any = None

    def __call__(self, url: str) -> bytes:
        from urllib.parse import urlsplit

        from . import github
        from .refs import StoreLocation
        from .store import max_download_bytes

        if self.fetcher is None:
            self.fetcher = github.Fetcher(
                github.client_factory(), github.github_token()
            )
        limit = max_download_bytes()
        parts = urlsplit(url)
        segments = parts.path.strip("/").split("/")
        if parts.hostname == "github.com" and len(segments) >= 2:
            location = StoreLocation("github.com", (segments[0], segments[1]))
            data: bytes = github.GitHubStore(location, self.fetcher).file(url, limit)
            return data
        data = self.fetcher.get(url, limit, what=url)
        return data

    def close(self) -> None:
        if self.fetcher is not None:
            self.fetcher.client.close()


def _entries(catalog: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for model in (catalog or {}).get("models", []) or []:
        for entry in model.get("versions", []) or []:
            found[f"{model.get('name')} {entry.get('version')}"] = entry
    return found


def _changes(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> List[str]:
    """What differs between two catalogs, by version, for `--check` output."""
    before, after = _entries(old), _entries(new)
    lines = [f"  new: {k}" for k in after if k not in before]
    lines += [f"  removed: {k}" for k in before if k not in after]
    lines += [f"  changed: {k}" for k in after if k in before and before[k] != after[k]]
    if not lines:
        lines.append("  store details, tags or ordering")
    return lines


def _cmd_store_index(args: argparse.Namespace) -> int:
    from .catalog import CATALOG_FILE
    from .config import write_atomic
    from .index import build_catalog, read_previous

    root = Path(args.dir)
    if not root.is_dir():
        raise RefError(f"{root}: no such folder")
    serializer = _serializer(args.estimators, not args.no_plugins)
    previous = read_previous(root)
    reader = _AssetReader()
    try:
        result = build_catalog(
            root,
            serializer=serializer,
            previous=previous,
            asset_reader=reader,
            refresh_assets=args.refresh_assets,
            verify=args.verify,
        )
    finally:
        reader.close()
    for note in result.notes:
        print(f"note: {note}", file=sys.stderr)
    if not result.ok:
        for problem in result.problems:
            print(f"problem: {problem}", file=sys.stderr)
        print(f"{len(result.problems)} problem(s); {CATALOG_FILE} not written.")
        return FAILED
    assert result.catalog is not None
    models = result.catalog["models"]
    count = f"{len(models)} models, {sum(len(m['versions']) for m in models)} versions"
    path = root / CATALOG_FILE
    current = path.read_text(encoding="utf-8") if path.exists() else None
    if args.check:
        if current == result.text:
            print(f"{CATALOG_FILE} is up to date ({count}).")
            return OK
        print(
            f"{CATALOG_FILE} is out of date; run `openmodels store index` and commit it:"
        )
        for line in _changes(previous, result.catalog):
            print(line)
        return FAILED
    if current == result.text:
        print(f"{CATALOG_FILE} is already up to date ({count}).")
        return OK
    write_atomic(path, result.text.encode("utf-8"))
    print(f"Wrote {path} ({count}).")
    return OK


# --- search ---------------------------------------------------------------------------------


def _register_search(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "search",
        help="search the models of the stores you added (openmodels-hub)",
        description="Search the cached catalogs; `openmodels store update` refreshes them.",
    )
    p.add_argument("text", nargs="?", default="", help="words in a name or description")
    p.add_argument("--task", help="regression, classification, transformation...")
    p.add_argument("--store", help="only this store (alias or location)")
    p.add_argument("--json", action="store_true", help="print as JSON")
    p.set_defaults(func=_run("search", _cmd_search))


def _cmd_search(args: argparse.Namespace) -> int:
    from .catalog import default_version
    from .config import StoreList
    from .store import parse_cached

    stores = StoreList()
    records = [stores.find(args.store)] if args.store else stores.records
    words = args.text.lower().split()
    found: List[Dict[str, Any]] = []
    for record in records:
        catalog = parse_cached(record)
        if not catalog:
            continue
        for model in catalog.get("models", []):
            text = " ".join(
                [model["name"], model.get("description", "")]
                + list(model.get("keywords", []))
            ).lower()
            if not all(w in text for w in words):
                continue
            version = default_version(model)
            task = version.get("signature", {}).get("outputs", {}).get("task")
            if args.task and task != args.task:
                continue
            found.append(
                {
                    "reference": f"{record.location}/{model['name']}",
                    "store": record.alias,
                    "version": version["version"],
                    "task": task,
                    "description": model.get("description", ""),
                }
            )
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return OK
    if not found:
        print(
            "No models found." if records else "No stores yet: `openmodels store add`."
        )
        return OK
    _table(
        ["MODEL", "VERSION", "TASK", "DESCRIPTION"],
        [
            [m["reference"], m["version"], m["task"] or "-", m["description"]]
            for m in found
        ],
    )
    return OK


# --- pull -----------------------------------------------------------------------------------


def _register_pull(subparsers: Any) -> None:
    p = subparsers.add_parser(
        "pull",
        help="download a model from the Hub or a store, checked before use (openmodels-hub)",
        description=(
            "REF is owner/name for a Hub model, with @3 for its version 3. For a store, it's "
            "gh:owner/repo/model or github.com/owner/repo/model, with :tag, @version "
            "or @sha256:<fingerprint>; or a model name with --store ALIAS. Without a "
            "selector, the latest version. The file is checked (size, fingerprint, inspect) "
            "before anything is built, then loaded to rerun its verification rows."
        ),
    )
    p.add_argument("ref", help="model reference")
    p.add_argument("--store", help="a store alias; REF is then the model name")
    p.add_argument(
        "-o", "--output", help="file to write (default: <model>-<version>.<format>)"
    )
    p.add_argument("--force", action="store_true", help="overwrite the output file")
    p.add_argument(
        "--no-verify",
        action="store_true",
        help="don't load the model to rerun its verification rows",
    )
    p.add_argument(
        "--estimators",
        action="append",
        metavar="MODULE:ATTR",
        help="register third-party estimator classes (repeatable)",
    )
    p.add_argument(
        "--no-plugins",
        action="store_true",
        help="don't use installed estimator plugins",
    )
    p.set_defaults(func=_run("pull", _cmd_pull))


def resolve_reference(text: str, store: Optional[str]) -> ModelRef:
    """A reference, or a model name in the store with alias (or location) `store`."""
    if store is None:
        return parse_ref(text)
    from .config import StoreList

    record = StoreList().find(store)
    name, selector = parse_model_name(text)
    return ModelRef(name, selector, store=record.store)


def _cmd_pull(args: argparse.Namespace) -> int:
    from .store import load_model

    ref = resolve_reference(args.ref, args.store)
    serializer = _serializer(args.estimators, not args.no_plugins)
    with _stores() as stores:
        fetched = stores.fetch(ref, serializer=serializer)
        _print_notices(stores)
    version = fetched.version
    publisher = f", published by {_owner(fetched.record)}" if fetched.record else ""
    print(f"From {fetched.location}{publisher}")
    if not args.no_verify:
        load_model(fetched, serializer=serializer)
    output = Path(
        args.output or f"{fetched.model['name']}-{version['version']}.{fetched.format}"
    )
    if output.exists() and not args.force:
        raise HubError(f"{output} exists; pass --force to overwrite it")
    shutil.copyfile(fetched.path, output)
    print(
        f"{fetched.reference} (sha256:{fetched.fingerprint[:12]}...) -> {output}"
        + (" [cached]" if fetched.from_cache else "")
    )
    if args.no_verify:
        print("Not loaded (--no-verify).")
    elif fetched.verification:
        methods = ", ".join(fetched.verification.get("methods", []))
        print(
            f"Verified: the model reproduces its {fetched.verification['rows']} stored "
            f"rows ({methods})."
        )
    else:
        print("Loaded; the file has no verification rows to rerun.")
    return OK
