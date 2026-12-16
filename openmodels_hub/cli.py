"""Commands added to the ``openmodels`` command line.

``openmodels`` calls :func:`register` through the ``openmodels.cli`` entry-point group with its
argparse subparsers object. Each command sets ``func``, which takes the parsed arguments and
returns an exit code.
"""

import argparse
from typing import Any


def register(subparsers: Any) -> None:
    """Add the ``store`` command group. Its subcommands (``add``, ``list``, ``search``,
    ``index``) and ``pull`` come with HS.2 and HS.3."""
    store = subparsers.add_parser(
        "store",
        help="work with model stores on GitHub (openmodels-hub)",
        description="Add model stores and pull models from them. Not implemented yet.",
    )
    store.set_defaults(func=lambda args: _not_implemented(store))


def _not_implemented(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    print("\nopenmodels store: not implemented yet in this development version.")
    return 2
