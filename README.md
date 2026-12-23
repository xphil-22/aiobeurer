# aiobeurer

Async Python client for the **beurer HealthManager Pro** cloud: the account behind the
HealthManager Pro app, which collects readings from beurer scales, blood pressure monitors,
pulse oximeters, thermometers, activity trackers and more.

The library is unofficial. It talks to the same endpoints as the app (observed from app
version 1.22.1), so beurer can change them at any time. It powers the
[Home Assistant integration](https://github.com/xphil-22/ha-beurer-healthmanager).

## Install

```bash
pip install aiobeurer
```

Python 3.12 or newer. The only dependency is `aiohttp`.

## Usage

```python
import asyncio
from aiobeurer import BeurerClient, record_time

async def main() -> None:
    async with BeurerClient("me@example.com", "secret") as client:  # region="us" for US accounts
        result = await client.get_records()
        weight = result.latest("weight")
        if weight:
            print(record_time(weight), weight["weight"], "kg")

asyncio.run(main())
```

In an application that already has an `aiohttp.ClientSession`, such as Home Assistant, pass it
in. The client then leaves it open:

```python
client = BeurerClient(email, password, session=session, region="eu")
await client.login()          # optional: checks the credentials right away
result = await client.get_records(history=True)
```

### API

| | |
|---|---|
| `BeurerClient(email, password, *, session=None, region="eu")` | One account. `region` is `"eu"` or `"us"`. |
| `await client.login()` | Logs in. Otherwise this happens on the first request. |
| `await client.get_records(history=False, max_pages=100)` | A `SyncResult`. By default the newest 100 records per category; with `history=True` the complete history. |
| `await client.get_profile()` | The account's profile and app settings as a dict. |
| `client.account_id`, `client.first_name` | From the access token. The account id stays the same when the e-mail changes. |
| `SyncResult.records` | `{category: [record, ...]}`, newest first, deleted entries removed. |
| `SyncResult.deleted` | `{category: {id, ...}}` reported as deleted by the cloud. |
| `SyncResult.latest(category)` | Newest record of a category, or `None`. |
| `record_time(record)` | Measurement time as an aware UTC `datetime`. |

Records are the plain dicts the cloud returns, for example
`{"id": 1700000000, "weight": 72.9, "bmi": 22.7, "bodyFat": 14.5, ...}`. Their fields depend on
the category and device. `CATEGORIES` lists the known categories.

Tokens are renewed on their own: with the refresh token first, then with the password if
needed.

### Errors

All errors derive from `BeurerError`:

- `BeurerAuthError`: the e-mail or password was rejected.
- `BeurerApiError`: any other failure (HTTP error, unexpected answer).
  - `BeurerConnectionError`: the cloud was unreachable or timed out.

## Command line

```bash
BEURER_EMAIL=me@example.com python -m aiobeurer            # summary per category
python -m aiobeurer --region us --history --json > all.json
```

The command asks for the password if `BEURER_PASSWORD` is not set. Nothing is written to disk.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/pytest && .venv/bin/ruff check . && .venv/bin/mypy
```

To release, bump `__version__` in `src/aiobeurer/__init__.py` and push a tag `vX.Y.Z`. The
GitHub workflow then publishes the package to PyPI with trusted publishing.

## License

MIT. Not affiliated with or endorsed by Beurer GmbH.
