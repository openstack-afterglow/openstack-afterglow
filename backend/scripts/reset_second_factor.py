#!/usr/bin/env python3
"""Host recovery: remove the TOTP second factor of one user.

For the case that no system administrator can log in any more (lost authenticator and
recovery codes, or Keystone no longer accepts ``totp``). It clears the user's Keystone
MFA rules, the Afterglow row and every ``totp`` credential, in the order the service
uses, and ends the user's sessions. It works whether ``[security].totp_enabled`` is on
or off and can be repeated after a failure.

Run in the backend container with the deployment's configuration:

  python scripts/reset_second_factor.py --user-id <Keystone user id>

A system administrator has to set up a new factor at the next login. Rules that an
operator wrote by hand are not touched; clear them in Keystone first.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def reset(user_id: str) -> None:
    from app.config import get_settings
    from app.database import close_db, init_db
    from app.services import second_factor_enrolment as enrolment

    init_db(get_settings().database_url)
    try:
        await enrolment._remove(user_id)
    finally:
        await close_db()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user-id", required=True, help="Keystone user id")
    user_id = parser.parse_args().user_id
    try:
        asyncio.run(reset(user_id))
    except Exception as exc:
        # Never print the exception text: a Keystone error can quote what was sent.
        print(
            f"Reset failed ({type(exc).__name__}: {getattr(exc, 'code', 'error')}); nothing is half-locked, run it again."
        )
        return 1
    print(f"Second factor of {user_id} removed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
