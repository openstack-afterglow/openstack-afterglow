#!/usr/bin/env python3
"""Replace the project roles project_member and project_reader by member and reader, then delete them.

Without --apply nothing is changed. Run it in the backend container of the release that no longer
uses the two roles, with the deployment's configuration. Read docs/operations/retire-project-roles.md
first: it has the order of the steps, the risks and the way back.

  python scripts/retire_project_roles.py                                  what would happen
  python scripts/retire_project_roles.py --snapshot FILE                  the same, and write the snapshot
  python scripts/retire_project_roles.py --snapshot FILE --apply          migrate; repeat it after an interruption
  python scripts/retire_project_roles.py --snapshot FILE --rollback       what the way back would do
  python scripts/retire_project_roles.py --snapshot FILE --rollback --apply

Exit codes: 0 done or nothing to do, 1 a service failed (run it again), 3 refused, the reason is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", type=Path, help="JSON file with the state before; keep it for the way back")
    parser.add_argument("--apply", action="store_true", help="write; without it this is a dry run")
    parser.add_argument("--rollback", action="store_true", help="restore roles, rules and assignments")
    parser.add_argument(
        "--accept",
        nargs="+",
        action="extend",
        default=[],
        metavar="ID",
        help="access entry or trust that may stop working",
    )
    parser.add_argument(
        "--without-database", action="store_true", help="Keystone only; for an installation without Afterglow data"
    )
    return parser


def run(options, runner) -> None:
    from app.config import get_settings
    from app.database import close_db, get_session_factory, init_db
    from app.services import keystone
    from app.services.retired_role_migration import Identity, Migration, NoStore, Refused
    from app.services.retired_role_store import Store

    settings = get_settings()
    endpoint = {"interface": settings.os_interface, "region_name": settings.os_region_name}
    client = keystone._get_admin_ks_client()
    try:
        if options.without_database:
            store = NoStore()
        else:
            init_db(settings.database_url)
            factory = get_session_factory()
            if factory is None:
                raise Refused("The Afterglow database is not configured")
            store = Store(factory, runner)
        migration = Migration(
            Identity(client.session, **endpoint), store, keystone.service_user_id(), frozenset(options.accept)
        )
        if options.rollback:
            migration.rollback(options.snapshot, write=options.apply)
        elif options.apply:
            migration.apply(options.snapshot)
        else:
            migration.dry_run(options.snapshot)
    finally:
        if not options.without_database:
            runner.run(close_db())


def main(argv=None) -> int:
    from app.services.retired_role_migration import Refused

    parser = _parser()
    options = parser.parse_args(argv)
    if (options.apply or options.rollback) and options.snapshot is None:
        parser.error("--apply and --rollback need --snapshot")
    try:
        with asyncio.Runner() as runner:
            run(options, runner)
    except Refused as exc:
        print(f"REFUSED: {exc}")
        return 3
    except RuntimeError as exc:  # Our own text: a method, a path and a status.
        print(f"FAILED: {exc}. Run the same command again.")
        return 1
    except Exception as exc:
        # Other errors can quote a request with secrets in it.
        print(f"FAILED ({type(exc).__name__}). Run the same command again.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
