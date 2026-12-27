"""openmodels-hub: share openmodels files through model stores on GitHub and the openmodels Hub.

The core ``openmodels`` library stays network-free; everything that talks to a network lives here
and plugs into the ``openmodels`` command through the ``openmodels.cli`` entry-point group.
"""

from importlib.metadata import PackageNotFoundError, version
from typing import Any, Optional

try:
    __version__ = version("openmodels-hub")
except PackageNotFoundError:  # running from a source tree that isn't installed
    __version__ = "0+unknown"

from .errors import (  # noqa: E402
    CatalogError,
    HubError,
    IntegrityError,
    NotFoundError,
    RefError,
    TransferError,
)


def load(
    ref: str,
    store: Optional[str] = None,
    serializer: Any = None,
    verify: Any = None,
) -> Any:
    """Load a model from the Hub or a store, checked before anything is built.

    Parameters
    ----------
    ref : str
        A Hub model, ``owner/name``, optionally with ``@3`` for its version 3 or
        ``@sha256:<fingerprint>``; without one, the latest version. A private one needs
        `openmodels login`, or a key in ``OPENMODELS_HUB_TOKEN``.

        Or a store model: ``gh:owner/repo/model`` or ``github.com/owner/repo/model``, optionally with
        ``:tag``, ``@version`` or ``@sha256:<fingerprint>``; without one, the ``latest`` tag.
        With `store`, only the model name and selector.
    store : str, optional
        Alias (or location) of a store you added.
    serializer : ModelSerializer, optional
        The serializer to check and load with, e.g.
        ``SklearnSerializer(custom_estimators=...)`` for third-party estimators.
    verify : None, bool or "warn", optional
        As in ``openmodels.SerializationManager.load``: None reruns the file's verification
        rows when it has them.

    Returns
    -------
    The fitted model.

    Examples
    --------
    >>> model = openmodels_hub.load("alice/soil-oc@3")
    >>> model = openmodels_hub.load("gh:acme/spectra-models/soil-oc@1.2.0")
    """
    from .cli import resolve_reference
    from .store import Stores, load_model

    model_ref = resolve_reference(ref, store)
    with Stores() as stores:
        fetched = stores.fetch(model_ref, serializer=serializer)
    return load_model(fetched, serializer=serializer, verify=verify)


__all__ = [
    "CatalogError",
    "HubError",
    "IntegrityError",
    "NotFoundError",
    "RefError",
    "TransferError",
    "__version__",
    "load",
]
