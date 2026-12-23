"""History paging (no network: `_sync` is replaced by fake pages)."""
from __future__ import annotations

from typing import Any

import pytest

from aiobeurer import BeurerClient

T0 = 1_700_000_000


class FakeCloud:
    """Serves `weight` pages like the cloud: newest first, `endTime` is an exclusive cursor."""

    def __init__(self, page_sizes: list[int], stuck: bool = False, deleted: list[int] | None = None) -> None:
        ids = list(range(T0, T0 - sum(page_sizes) * 60, -60))
        self.pages: list[list[int]] = []
        for size in page_sizes:
            self.pages.append(ids[:size])
            ids = ids[size:]
        self.stuck = stuck
        self.deleted = deleted or []
        self.calls: list[int | None] = []

    async def sync(self, end_time: int | None = None) -> dict[str, Any]:
        self.calls.append(end_time)
        if self.stuck and end_time is not None:
            page = self.pages[0]  # broken cursor: always the same page
        else:
            page = next((p for p in self.pages if end_time is None or (p and p[0] < end_time)), [])
        return {
            "weight": {"data": [{"id": i, "weight": 70.0} for i in page], "deleted": self.deleted},
            "myHeartFavorite": "ignored, not a dict",
        }


def _client(cloud: FakeCloud) -> BeurerClient:
    client = BeurerClient("a@b.c", "pw")
    client._sync = cloud.sync  # type: ignore[method-assign]
    return client


async def test_history_continues_after_short_pages() -> None:
    """Pages of 79, 76 and 66 records are followed by an empty page."""
    cloud = FakeCloud([79, 76, 66])
    result = await _client(cloud).get_records(history=True)
    assert len(result.records["weight"]) == 221
    assert len(cloud.calls) == 4  # three pages plus the empty one that ends paging


async def test_without_history_only_first_page() -> None:
    cloud = FakeCloud([79, 76, 66])
    result = await _client(cloud).get_records()
    assert len(result.records["weight"]) == 79
    assert cloud.calls == [None]
    assert "myHeartFavorite" not in result.records


async def test_stops_when_cursor_does_not_move() -> None:
    cloud = FakeCloud([50, 50], stuck=True)
    result = await _client(cloud).get_records(history=True)
    assert len(result.records["weight"]) == 50
    assert len(cloud.calls) == 2


@pytest.mark.parametrize("max_pages", [1, 3])
async def test_max_pages_limit(max_pages: int) -> None:
    cloud = FakeCloud([10] * 10)
    result = await _client(cloud).get_records(history=True, max_pages=max_pages)
    assert len(result.records["weight"]) == 10 * max_pages
    assert len(cloud.calls) == max_pages


async def test_sorted_newest_first_and_deleted_removed() -> None:
    cloud = FakeCloud([5], deleted=[T0, {"id": T0 - 60}])  # type: ignore[list-item]
    result = await _client(cloud).get_records()
    ids = [r["id"] for r in result.records["weight"]]
    assert ids == [T0 - 120, T0 - 180, T0 - 240]
    assert result.deleted["weight"] == {str(T0), str(T0 - 60)}
    assert result.latest("weight") == {"id": T0 - 120, "weight": 70.0}
    assert result.latest("sleep") is None
