"""Result types and record helpers."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

# Plausible range for "the value is a unix timestamp" (2000-01-01 .. 2100-01-01).
_TS_MIN, _TS_MAX = 946_684_800, 4_102_444_800

Record = dict[str, Any]


def record_time(record: Record) -> datetime | None:
    """Measurement time of a record, or None if it carries no usable timestamp.

    For every observed category `id` is the unix timestamp (seconds) of the measurement;
    `itemUpdate` is the fallback.
    """
    for key in ("id", "itemUpdate"):
        try:
            ts = int(record.get(key))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if _TS_MIN < ts < _TS_MAX:
            return datetime.fromtimestamp(ts, tz=UTC)
    return None


def _sort_key(record: Record) -> float:
    ts = record_time(record)
    return ts.timestamp() if ts else 0.0


@dataclass
class SyncResult:
    """Records of one sync, per category."""

    #: category -> records, newest first, entries reported as deleted removed
    records: dict[str, list[Record]] = field(default_factory=dict)
    #: category -> ids the cloud reported as deleted
    deleted: dict[str, set[str]] = field(default_factory=dict)

    def latest(self, category: str) -> Record | None:
        """Newest record of a category, or None."""
        recs = self.records.get(category)
        return recs[0] if recs else None
