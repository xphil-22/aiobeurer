"""HTTP behaviour of the client against a local fake of the beurer cloud."""
from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import aiobeurer.client
from aiobeurer import (
    BeurerApiError,
    BeurerAuthError,
    BeurerClient,
    BeurerConnectionError,
    record_time,
)


def jwt(**claims: object) -> str:
    def enc(d: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    return f"{enc({'alg': 'none'})}.{enc(dict(claims))}.sig"


def token(n: int = 1, expires_in: int = 3600) -> web.Response:
    return web.json_response(
        {"access_token": jwt(sub="acc-1", firstname="Sophie", n=n), "refresh_token": f"R{n}", "expires_in": expires_in}
    )


class FakeCloud:
    """Answers each endpoint from a queue of responses (the last one repeats) and records requests."""

    def __init__(self) -> None:
        self.answers: dict[str, list[web.StreamResponse]] = {"token": [], "sync": [], "user": []}
        self.requests: dict[str, list[dict[str, Any]]] = {"token": [], "sync": [], "user": []}
        self.delay = 0.0
        app = web.Application()
        app.router.add_post("/connect/token", self._handler("token"))
        app.router.add_post("/api/v1.1/sync", self._handler("sync"))
        app.router.add_get("/api/v1/user", self._handler("user"))
        self.server = TestServer(app)

    def _handler(self, name: str) -> Any:
        async def handle(request: web.Request) -> web.StreamResponse:
            form = dict(await request.post()) if name == "token" else {}
            self.requests[name].append(
                {"form": form, "query": dict(request.query), "auth": request.headers.get("Authorization")}
            )
            if self.delay:
                await asyncio.sleep(self.delay)
            queue = self.answers[name]
            answer = queue.pop(0) if len(queue) > 1 else queue[0]
            # a Response can only be sent once: hand out a copy
            return web.Response(body=answer.body, status=answer.status, content_type=answer.content_type)

        return handle

    def grants(self) -> list[str]:
        return [r["form"]["grant_type"] for r in self.requests["token"]]


@pytest.fixture
async def cloud(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FakeCloud]:
    fake = FakeCloud()
    await fake.server.start_server()
    base = str(fake.server.make_url("")).rstrip("/")
    monkeypatch.setattr(aiobeurer.client, "SSO_URL", base)
    monkeypatch.setitem(aiobeurer.client.API_URLS, "eu", base)
    monkeypatch.setitem(aiobeurer.client.API_URLS, "us", base)
    yield fake
    await fake.server.close()


@pytest.fixture
async def client(cloud: FakeCloud) -> AsyncIterator[BeurerClient]:
    async with aiohttp.ClientSession() as session:
        yield BeurerClient("a@b.c", "pw", session=session)


async def test_login_reads_claims(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    await client.login()
    assert client.account_id == "acc-1"
    assert client.first_name == "Sophie"
    form = cloud.requests["token"][0]["form"]
    assert form["grant_type"] == "password"
    assert form["username"] == "a@b.c"
    assert form["client_id"] == "beurersso"


@pytest.mark.parametrize("status", [400, 401])
async def test_wrong_credentials(cloud: FakeCloud, client: BeurerClient, status: int) -> None:
    cloud.answers["token"] = [web.Response(status=status, text='{"error":"invalid_grant"}')]
    with pytest.raises(BeurerAuthError):
        await client.login()


async def test_token_server_error(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [web.Response(status=500, text="boom")]
    with pytest.raises(BeurerApiError) as err:
        await client.login()
    assert not isinstance(err.value, BeurerAuthError)


async def test_token_without_access_token(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [web.json_response({"error": "?"})]
    with pytest.raises(BeurerApiError, match="access_token"):
        await client.login()


async def test_connection_error(cloud: FakeCloud, client: BeurerClient) -> None:
    await cloud.server.close()
    with pytest.raises(BeurerConnectionError):
        await client.login()


async def test_timeout(cloud: FakeCloud, client: BeurerClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aiobeurer.client, "_TOKEN_TIMEOUT", aiohttp.ClientTimeout(total=0.05))
    cloud.answers["token"] = [token()]
    cloud.delay = 0.5
    with pytest.raises(BeurerConnectionError, match="timeout"):
        await client.login()


async def test_get_records_logs_in_and_syncs(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [web.json_response({"weight": {"data": [{"id": 1_700_000_000, "weight": 71.5}]}})]
    result = await client.get_records()
    assert result.latest("weight") == {"id": 1_700_000_000, "weight": 71.5}
    req = cloud.requests["sync"][0]
    assert req["query"] == {"takeCount": "100"}
    assert req["auth"] == f"Bearer {jwt(sub='acc-1', firstname='Sophie', n=1)}"


async def test_history_sends_end_time(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [
        web.json_response({"weight": {"data": [{"id": 1_700_000_100}, {"id": 1_700_000_000}]}}),
        web.json_response({"weight": {"data": []}}),
    ]
    await client.get_records(history=True)
    assert [r["query"].get("endTime") for r in cloud.requests["sync"]] == [None, "1700000000"]


async def test_token_is_reused(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [web.json_response({})]
    await client.get_records()
    await client.get_records()
    assert cloud.grants() == ["password"]


async def test_401_renews_token_with_refresh_token(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token(1), token(2)]
    cloud.answers["sync"] = [web.Response(status=401), web.json_response({})]
    await client.get_records()
    assert cloud.grants() == ["password", "refresh_token"]
    assert cloud.requests["token"][1]["form"]["refresh_token"] == "R1"
    assert cloud.requests["sync"][1]["auth"].endswith(jwt(sub="acc-1", firstname="Sophie", n=2))


async def test_rejected_refresh_token_falls_back_to_password(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token(1, expires_in=0), web.Response(status=400, text="invalid_grant"), token(3)]
    cloud.answers["user"] = [web.json_response({"unit": "kg"})]
    await client.login()  # expires at once, so the next request renews it
    assert await client.get_profile() == {"unit": "kg"}
    assert cloud.grants() == ["password", "refresh_token", "password"]


async def test_401_twice_raises_auth_error(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [web.Response(status=401)]
    with pytest.raises(BeurerAuthError):
        await client.get_records()


async def test_sync_http_error(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [web.Response(status=503, text="maintenance")]
    with pytest.raises(BeurerApiError, match="503"):
        await client.get_records()


async def test_concurrent_requests_log_in_once(cloud: FakeCloud, client: BeurerClient) -> None:
    cloud.answers["token"] = [token()]
    cloud.answers["sync"] = [web.json_response({})]
    cloud.answers["user"] = [web.json_response({})]
    await asyncio.gather(client.get_records(), client.get_profile(), client.get_records())
    assert cloud.grants() == ["password"]


async def test_own_session_is_created_and_closed(cloud: FakeCloud) -> None:
    cloud.answers["token"] = [token()]
    async with BeurerClient("a@b.c", "pw", region="us") as client:
        await client.login()
        session = client._session
        assert session is not None
    assert session.closed


async def test_passed_session_stays_open(cloud: FakeCloud) -> None:
    async with aiohttp.ClientSession() as session:
        async with BeurerClient("a@b.c", "pw", session=session):
            pass
        assert not session.closed


def test_unknown_region() -> None:
    with pytest.raises(ValueError):
        BeurerClient("a@b.c", "pw", region="moon")


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"id": 1_700_000_000}, datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)),
        ({"id": "1700000000"}, datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)),
        ({"id": 5, "itemUpdate": 1_700_000_000}, datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)),
        ({"id": "abc"}, None),
        ({}, None),
    ],
)
def test_record_time(record: dict[str, object], expected: datetime | None) -> None:
    assert record_time(record) == expected
