"""Errors raised by openmodels-hub. The command line prints them without a traceback."""


class HubError(Exception):
    """Base class: something the user can act on (a bad reference, a missing store, a file
    that fails a check). Exit code 1."""


class RefError(HubError):
    """A model or store reference that can't be parsed. Exit code 2 on the command line."""


class CatalogError(HubError):
    """A store catalog that can't be read or breaks the format's rules."""


class NotFoundError(HubError):
    """A store, model, version or tag that doesn't exist (or isn't visible with the token)."""


class IntegrityError(HubError):
    """A downloaded file that doesn't match its catalog entry or fails inspection. Nothing is
    built from it and it isn't cached."""


class TransferError(HubError):
    """A download that failed: network error, HTTP error, or a file larger than allowed."""
