"""Command line check: `python -m aiobeurer [--region us] [--history] [--json]`.

Reads BEURER_EMAIL / BEURER_PASSWORD from the environment or asks for them, logs in and
prints what the cloud returns per category. Nothing is written to disk.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from dataclasses import asdict

from . import REGIONS, BeurerClient, BeurerError, record_time


async def _run(args: argparse.Namespace, email: str, password: str) -> int:
    async with BeurerClient(email, password, region=args.region) as client:
        try:
            await client.login()
            result = await client.get_records(history=args.history)
        except BeurerError as err:
            print(f"error: {type(err).__name__}: {err}", file=sys.stderr)
            return 1
    if args.json:
        data = asdict(result)
        data["deleted"] = {k: sorted(v) for k, v in data["deleted"].items()}
        json.dump(data, sys.stdout, indent=2, default=str)
        print()
        return 0
    print(f"account {client.account_id}  ({client.first_name or 'no name'})")
    for category, recs in sorted(result.records.items()):
        if not recs:
            continue
        newest = record_time(recs[0])
        print(f"  {category:16} {len(recs):5} records, newest {newest:%Y-%m-%d %H:%M} UTC" if newest
              else f"  {category:16} {len(recs):5} records")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="aiobeurer", description="Log in to beurer HealthManager Pro and show the records per category."
    )
    parser.add_argument("--region", choices=REGIONS, default="eu")
    parser.add_argument("--history", action="store_true", help="fetch the complete history")
    parser.add_argument("--json", action="store_true", help="print all records as JSON")
    args = parser.parse_args()
    email = os.environ.get("BEURER_EMAIL") or input("E-mail: ")
    password = os.environ.get("BEURER_PASSWORD") or getpass.getpass("Password: ")
    sys.exit(asyncio.run(_run(args, email, password)))


if __name__ == "__main__":
    main()
