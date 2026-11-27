"""
Custom exceptions and error-handling utilities for the SRCNet client library.

All domain-specific exceptions inherit from :class:`CustomException` so the
:func:`handle_exceptions` decorator can distinguish them from unexpected
third-party errors and display the appropriate helpdesk prompt.

Exception hierarchy
-------------------
``CustomException``
  ├── ``NoAccessTokenFoundInResponse``
  ├── ``QueryRegionSearchAreaUndefined``
  ├── ``QueryRegionSearchAreaAmbiguous``
  ├── ``UnsupportedAccessProtocol``
  ├── ``UnsupportedOIDCFlow``
  └── ``DownloadFailed``
"""
import requests
import traceback
from functools import wraps

from astropy import log

from ._redact import redact_secrets


def handle_exceptions(func):
    """Decorator that catches all exceptions, logs them, shows a helpdesk table, then re-raises.

    Three tiers of handling:
    - ``requests.HTTPError`` — extracts the server response body for context.
    - ``CustomException`` — uses the structured ``.message`` attribute.
    - Anything else — formats the full traceback for diagnostics.

    Tokens and URL query strings are redacted from the message (see
    :func:`~astroquery.srcnet._redact.redact_secrets`) before it is logged,
    shown in the helpdesk table or raised.

    The re-raised exception is always a plain ``Exception`` so callers do not
    need to import the original exception type. It is raised ``from None``:
    the original exception, whose message may quote a token-bearing URL, is
    not chained into the traceback a notebook prints.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except requests.exceptions.HTTPError as e:
            # str(e) quotes the full URL, which may carry a token: redact it.
            detail = redact_secrets("Error during request: {exception}, response: {response_text}".format(
                exception=e,
                response_text=e.response.text if e.response is not None else "No response"
            ))
            log.critical(detail)
            _show_helpdesk(detail)
            raise Exception(detail) from None
        except CustomException as e:
            detail = redact_secrets(e.message)
            log.critical(detail)
            _show_helpdesk(detail)
            raise Exception(detail) from None
        except Exception as e:
            log.critical(redact_secrets(repr(e)))
            detail = redact_secrets("General error occurred: {}, traceback: {}".format(
                repr(e), ''.join(traceback.format_tb(e.__traceback__))))
            _show_helpdesk(detail)
            raise Exception(detail) from None
    return wrapper


def _show_helpdesk(description: str, steps: str = "") -> None:
    """Best-effort helpdesk display — silently swallowed if IPython is unavailable."""
    try:
        from ._helpdesk import show_helpdesk_table
        show_helpdesk_table(description, steps=steps)
    except Exception:
        pass


class CustomException(Exception):
    """Base class for all SRCNet domain exceptions.

    Subclasses must set ``self.message`` before calling ``super().__init__``
    so that :func:`handle_exceptions` can display it without introspecting
    the exception args.
    """
    pass


class NoAccessTokenFoundInResponse(CustomException):
    """Raised when the OIDC token response does not contain an access token."""

    def __init__(self):
        self.message = "No access token found in response."
        super().__init__(self.message)


class QueryRegionSearchAreaUndefined(CustomException):
    """Raised when a region query is called without specifying a search area."""

    def __init__(self):
        self.message = "Must specify either a radius or both width and height."
        super().__init__(self.message)


class QueryRegionSearchAreaAmbiguous(CustomException):
    """Raised when both a radius and width/height are specified simultaneously."""

    def __init__(self):
        self.message = "Must specify one of either a radius or (both) width and height."
        super().__init__(self.message)


class UnsupportedAccessProtocol(CustomException):
    """Raised when a data-access URL uses a protocol the client cannot handle."""

    def __init__(self, protocol):
        self.message = "Unsupported access protocol: {protocol}".format(protocol=protocol)
        super().__init__(self.message)


class UnsupportedOIDCFlow(CustomException):
    """Raised when the requested OIDC flow is not implemented by the client."""

    def __init__(self, oidc_flow):
        self.message = "The {} flow is not supported".format(oidc_flow)
        super().__init__(self.message)


class OffsetNotSupported(CustomException):
    """Raised when a page past the first is asked of a TAP service that rejects ``OFFSET``."""

    def __init__(self, tap_url):
        self.message = (
            "The TAP service at {url} does not support OFFSET, so page > 1 can't be requested "
            "directly. Page with the keyset cursor instead: pass the previous page's "
            "meta['next_after'] as after=."
        ).format(url=tap_url)
        super().__init__(self.message)


class DownloadFailed(CustomException):
    """Raised when no site holding a file could serve it; *failures* gives each site's reason."""

    def __init__(self, did, failures):
        self.failures = failures
        self.message = "No site could serve {did}. {reasons}".format(did=did, reasons="; ".join(failures) or "No replicas.")
        super().__init__(self.message)


class HomeCreationError(CustomException):
    """Raised when a site's user storage doesn't create your home folder.

    *status* is the service's HTTP status, *site* the site (or its host) and
    *body* the start of the service's answer, already redacted.
    """

    def __init__(self, status, site, body=""):
        self.status = status
        self.site = site
        self.body = body
        if status == 401:
            message = (f"The user storage at {site} did not accept your login token. "
                       "Log in again with SRCNet.login() and retry.")
        elif status == 403:
            message = (
                f"{site} does not let you create your home folder yourself. Open the site's CANFAR science "
                "portal once and start a session, which creates it, or ask the site's administrators to allow "
                "self-allocation for SRCNet users (a self-allocate group, or the SRCNet Permissions API rule "
                "for /home/{username})."
            )
        elif status >= 500:
            message = (
                f"The user storage at {site} failed while creating your home folder (error {status}). This is "
                "a site fault, often its POSIX mapper. Report it to the site's administrators with the details "
                f"below.\nDetails: {body}"
            )
        else:
            message = f"The user storage at {site} refused to create your home folder (error {status}): {body}"
        self.message = message
        super().__init__(self.message)
