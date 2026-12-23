"""Async client for the beurer HealthManager Pro cloud (unofficial)."""
from __future__ import annotations

from .client import BeurerClient
from .const import CATEGORIES, NON_MEASUREMENT_CATEGORIES, PAGE_SIZE, REGIONS
from .exceptions import BeurerApiError, BeurerAuthError, BeurerConnectionError, BeurerError
from .models import Record, SyncResult, record_time

__version__ = "0.1.0"

__all__ = [
    "CATEGORIES",
    "NON_MEASUREMENT_CATEGORIES",
    "PAGE_SIZE",
    "REGIONS",
    "BeurerApiError",
    "BeurerAuthError",
    "BeurerClient",
    "BeurerConnectionError",
    "BeurerError",
    "Record",
    "SyncResult",
    "__version__",
    "record_time",
]
