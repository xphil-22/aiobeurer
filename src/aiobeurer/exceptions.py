"""Exceptions raised by aiobeurer."""
from __future__ import annotations


class BeurerError(Exception):
    """Base class of every aiobeurer error."""


class BeurerAuthError(BeurerError):
    """The cloud rejected the credentials or the refresh token."""


class BeurerApiError(BeurerError):
    """Any other failure: HTTP error, unexpected answer."""


class BeurerConnectionError(BeurerApiError):
    """The cloud could not be reached or did not answer in time."""
