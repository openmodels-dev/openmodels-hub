"""openmodels-hub: share openmodels files through model stores on GitHub and the openmodels Hub.

The core ``openmodels`` library stays network-free; everything that talks to a network lives here
and plugs into the ``openmodels`` command through the ``openmodels.cli`` entry-point group.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("openmodels-hub")
except PackageNotFoundError:  # running from a source tree that isn't installed
    __version__ = "0+unknown"

__all__ = ["__version__"]
