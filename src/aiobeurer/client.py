"""Async client for the beurer HealthManager Pro cloud (unofficial)."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import time
from types import TracebackType
from typing import Any, Self

import aiohttp

from .const import API_URLS, CLIENT_ID, CLIENT_SECRET, PAGE_SIZE, SCOPE, SSO_URL
from .exceptions import BeurerApiError, BeurerAuthError, BeurerConnectionError, BeurerError
from .models import Record, SyncResult, _sort_key

_TOKEN_TIMEOUT = aiohttp.ClientTimeout(total=30)
_SYNC_TIMEOUT = aiohttp.ClientTimeout(total=60)
# Renew the access token this many seconds before it expires.
_EXPIRY_MARGIN = 60


def _jwt_claims(token: str) -> dict[str, Any]:
    """Claims of a JWT, without verifying it (only used to read account id and name)."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return {}
    return claims if isinstance(claims, dict) else {}


class BeurerClient:
    """Client for one HealthManager Pro account.

    Pass your own `aiohttp.ClientSession` (it is left open), or use the client as an async
    context manager, which creates a session and closes it again.

        async with BeurerClient("me@example.com", "secret") as client:
            result = await client.get_records()
            print(result.latest("weight"))
    """

    def __init__(
        self,
        email: str,
        password: str,
        *,
        session: aiohttp.ClientSession | None = None,
        region: str = "eu",
    ) -> None:
        if region not in API_URLS:
            raise ValueError(f"unknown region {region!r}, expected one of {', '.join(API_URLS)}")
        self._email = email
        self._password = password
        self._session = session
        self._own_session = session is None
        self._base = API_URLS[region]
        self.region = region
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at = 0.0
        self._token_lock = asyncio.Lock()
        #: claims of the current access token (sub, firstname, ...)
        self.claims: dict[str, Any] = {}

    # -- session handling ---------------------------------------------------------------

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the session if the client created it."""
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._own_session = True
        return self._session

    # -- account ------------------------------------------------------------------------

    @property
    def account_id(self) -> str | None:
        """Stable account id (`sub` claim); stays the same when the e-mail changes."""
        return self.claims.get("sub")

    @property
    def first_name(self) -> str | None:
        """First name stored in the account, if any."""
        return self.claims.get("firstname") or None

    # -- authentication -----------------------------------------------------------------

    async def _token_request(self, form: dict[str, Any]) -> None:
        form = {**form, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "scope": SCOPE, "version": "2"}
        try:
            async with self._get_session().post(
                f"{SSO_URL}/connect/token", data=form, timeout=_TOKEN_TIMEOUT
            ) as resp:
                if resp.status in (400, 401):
                    raise BeurerAuthError(await resp.text())
                if resp.status != 200:
                    raise BeurerApiError(f"token endpoint HTTP {resp.status}: {await resp.text()}")
                tok = await resp.json(content_type=None)
        except aiohttp.ClientError as err:
            raise BeurerConnectionError(f"token endpoint: {err}") from err
        except TimeoutError as err:
            raise BeurerConnectionError("token endpoint timeout") from err
        if not isinstance(tok, dict) or not tok.get("access_token"):
            raise BeurerApiError("token endpoint returned no access_token")
        self._access_token = tok["access_token"]
        self._refresh_token = tok.get("refresh_token") or self._refresh_token
        self._expires_at = time.monotonic() + int(tok.get("expires_in", 3600)) - _EXPIRY_MARGIN
        self.claims = _jwt_claims(tok["access_token"]) or self.claims

    async def login(self) -> None:
        """Log in with e-mail and password. Raises BeurerAuthError on wrong credentials."""
        async with self._token_lock:
            await self._password_login()

    async def _password_login(self) -> None:
        await self._token_request({"grant_type": "password", "username": self._email, "password": self._password})

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._token_lock:
            if not force and self._access_token and time.monotonic() < self._expires_at:
                return self._access_token
            if self._refresh_token:
                try:
                    await self._token_request({"grant_type": "refresh_token", "refresh_token": self._refresh_token})
                except BeurerConnectionError:
                    raise
                except BeurerError:
                    self._refresh_token = None
                else:
                    assert self._access_token is not None
                    return self._access_token
            await self._password_login()
            assert self._access_token is not None
            return self._access_token

    # -- requests -----------------------------------------------------------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        request_timeout: aiohttp.ClientTimeout | None = None,
    ) -> Any:
        """Authorized request; on 401 the token is renewed once and the request repeated."""
        token = await self._ensure_token()
        for attempt in range(2):
            try:
                async with self._get_session().request(
                    method,
                    f"{self._base}{path}",
                    params=params,
                    json=json_body,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=request_timeout or _TOKEN_TIMEOUT,
                ) as resp:
                    if resp.status == 401:
                        if attempt == 0:
                            token = await self._ensure_token(force=True)
                            continue
                        raise BeurerAuthError(f"{path}: unauthorized after token refresh")
                    if resp.status != 200:
                        raise BeurerApiError(f"{path}: HTTP {resp.status}: {await resp.text()}")
                    return await resp.json(content_type=None)
            except aiohttp.ClientError as err:
                raise BeurerConnectionError(f"{path}: {err}") from err
            except TimeoutError as err:
                raise BeurerConnectionError(f"{path}: timeout") from err
        raise BeurerAuthError(f"{path}: unauthorized after token refresh")  # pragma: no cover

    async def get_profile(self) -> dict[str, Any]:
        """User profile and app settings (unit formats etc.)."""
        data = await self._request("GET", "/api/v1/user")
        return data if isinstance(data, dict) else {}

    async def _sync(self, end_time: int | None = None) -> dict[str, Any]:
        """One page of /api/v1.1/sync; `end_time` is an exclusive cursor (oldest id seen)."""
        params: dict[str, Any] = {"takeCount": PAGE_SIZE}
        if end_time is not None:
            params["endTime"] = end_time
        data = await self._request("POST", "/api/v1.1/sync", params=params, json_body={}, request_timeout=_SYNC_TIMEOUT)
        return data if isinstance(data, dict) else {}

    async def get_records(self, history: bool = False, max_pages: int = 100) -> SyncResult:
        """Records of every category, newest first.

        Without `history` only the newest PAGE_SIZE entries per category are returned. With
        `history` older pages are fetched per category via endTime=<oldest id> (exclusive),
        which returns the complete history of the account. The cloud also returns pages with
        fewer than PAGE_SIZE entries while older ones exist, so paging only stops at an empty
        page, a cursor that does not move or after `max_pages` pages per category.
        """
        result = SyncResult()
        pages: dict[str, int | None] = {}  # category -> oldest id of the last page
        self._merge(result, await self._sync(), pages)
        if history:
            for category in list(pages):
                oldest = pages[category]
                fetched = 1
                while oldest is not None and fetched < max_pages:
                    sub: dict[str, int | None] = {}
                    self._merge(result, await self._sync(oldest), sub, only=category)
                    new_oldest = sub.get(category)
                    if new_oldest is None or new_oldest >= oldest:
                        break
                    oldest = new_oldest
                    fetched += 1
        for category, recs in result.records.items():
            gone = result.deleted.get(category, set())
            unique = {str(r.get("id")): r for r in recs if str(r.get("id")) not in gone}
            result.records[category] = sorted(unique.values(), key=_sort_key, reverse=True)
        return result

    @staticmethod
    def _merge(result: SyncResult, raw: dict[str, Any], pages: dict[str, int | None], only: str | None = None) -> None:
        for category, block in raw.items():
            if not isinstance(block, dict) or (only and category != only):
                continue
            data: list[Record] = [r for r in block.get("data") or [] if isinstance(r, dict)]
            ids: list[int] = []
            for rec in data:
                with contextlib.suppress(TypeError, ValueError):
                    ids.append(int(rec.get("id")))  # type: ignore[arg-type]
            pages[category] = min(ids) if ids else None
            result.records.setdefault(category, []).extend(data)
            result.deleted.setdefault(category, set()).update(
                str(d.get("id") if isinstance(d, dict) else d) for d in block.get("deleted") or []
            )
