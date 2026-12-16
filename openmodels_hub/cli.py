"""Commands added to the ``openmodels`` command line.

``openmodels`` calls :func:`register` through the ``openmodels.cli`` entry-point group with its
argparse subparsers object. Each command sets ``func``, which takes the parsed arguments and
returns an exit code.
"""

import argparse
import importlib
import json
import shutil
import sys
import warnings
from inspect import isclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .errors import HubError, RefError
from .refs import ModelRef, parse_model_name, parse_ref

OK, FAILED, USAGE = 0, 1, 2


def register(subparsers: Any) -> None:
    """Add the ``store``, ``search`` and ``pull`` commands."""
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
        help="download a model from a store, checked before use (openmodels-hub)",
        description=(
            "REF is gh:owner/repo/model or github.com/owner/repo/model, with :tag, @version "
            "or @sha256:<fingerprint>; or a model name with --store ALIAS. Without a "
            "selector, the latest tag. The file is checked (size, fingerprint, inspect) "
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
    print(f"From {fetched.location}, published by {_owner(fetched.record)}")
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
