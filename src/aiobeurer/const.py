"""Endpoints and constants of the beurer HealthManager Pro cloud (observed from app 1.22.1)."""
from __future__ import annotations

from typing import Final

SSO_URL: Final = "https://sso.connect.beurer.com"
API_URLS: Final[dict[str, str]] = {
    "eu": "https://hmpro.connect.beurer.com",
    "us": "https://hmpro-us.connect.beurer.com",
}
REGIONS: Final = tuple(API_URLS)

# Public OAuth client of the official app (the same for every user, not a personal secret).
CLIENT_ID: Final = "beurersso"
CLIENT_SECRET: Final = "xm(n%TJe:~6s#5Sw"
SCOPE: Final = "offline_access hmanager hmanagerus sso"

# Records per category and page of /api/v1.1/sync.
PAGE_SIZE: Final = 100

# Categories returned by /api/v1.1/sync. `myHeartFavorite` (UI state of the app) is left out.
CATEGORIES: Final[tuple[str, ...]] = (
    "weight",
    "bloodPressure",
    "bloodGlucose",
    "pulseOximetry",
    "temperature",
    "ecg",
    "activity",
    "activityPulse",
    "sleep",
    "water",
    "medication",
    "medicine",
    "comment",
)
# Categories that hold lists or notes rather than measurements.
NON_MEASUREMENT_CATEGORIES: Final = frozenset({"medication", "medicine", "comment"})
