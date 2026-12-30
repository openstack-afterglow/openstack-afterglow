"""Rows that name an old project role by ID, and the command around the migration."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.account_spaces import PersonalProjectIntent
from app.models.db import GpuResidentInstance
from app.models.domain_iam import DomainEnrollment
from app.models.gpu_resident_volume import GpuVolumeLoanAccess
from app.services.retired_role_store import Store
from scripts import retire_project_roles

SOON = datetime.now(UTC) + timedelta(days=1)
NEW = {"old-member": "member", "old-reader": "reader"}


@pytest.fixture
def store(tmp_path):
    with asyncio.Runner() as runner:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'rows.db'}")

        async def tables():
            async with engine.begin() as connection:
                for model in (DomainEnrollment, PersonalProjectIntent, GpuVolumeLoanAccess, GpuResidentInstance):
                    await connection.run_sync(model.__table__.create)

        runner.run(tables())
        yield Store(async_sessionmaker(engine, expire_on_commit=False), runner)
        runner.run(engine.dispose())


def add(store, *rows):
    async def write():
        async with store.factory() as session, session.begin():
            session.add_all(rows)

    store.runner.run(write())


def get(store, model, key):
    async def read():
        async with store.factory() as session:
            return await session.get(model, key)

    return store.runner.run(read())


def enrollment(key, status="pending", **values):
    row = {"id": key, "kind": "invitation_multi", "email": "a@test.invalid", "token_hash": str(key), "expires_at": SOON}
    return DomainEnrollment(**row, status=status, **values)


def intent(status="accepted"):
    grants = [{"project_id": "old-member", "role_id": "old-reader", "phase": "granted"}]
    return PersonalProjectIntent(
        token_hash="hash",
        status=status,
        user_id="user",
        identity_domain_id="accounts",
        personal_domain_id="personal",
        personal_project_name="space",
        added_grants=grants,
        personal_quotas={},
    )


def test_pending_invitations_and_journals_move_to_the_new_ids_and_back(store):
    plan = [{"project_id": "p", "project_name": "P", "role_ids": ["old-member", "old-reader", "member"]}]
    add(store, enrollment(1, role_ids=plan), enrollment(2, role_ids=["old-reader"]), enrollment(3, role_ids=["x"]))
    add(store, intent())

    rows, running = store.plan(NEW)
    assert running == [] and len(rows) == 3
    json.dumps(rows)  # It goes into the snapshot.
    assert store.apply(rows) == [] and store.apply(rows) == []  # Repeating it is harmless.
    assert get(store, DomainEnrollment, 1).role_ids == [{**plan[0], "role_ids": ["member", "reader"]}]
    assert get(store, DomainEnrollment, 2).role_ids == ["reader"]
    # Only role IDs change, not a project that happens to have the same ID.
    assert get(store, PersonalProjectIntent, "hash").added_grants[0] == {
        "project_id": "old-member",
        "role_id": "reader",
        "phase": "granted",
    }
    assert store.plan(NEW) == ([], [])

    back = [{**row, "before": row["after"], "after": row["before"]} for row in rows]
    assert store.apply(back) == []
    assert get(store, DomainEnrollment, 1).role_ids == plan


def test_a_row_that_somebody_changed_or_uses_now_is_not_overwritten(store):
    add(store, enrollment(1, role_ids=["old-reader"]), enrollment(2, "granting", role_ids=["old-member"]))
    rows, running = store.plan(NEW)
    assert running == ["domain_enrollments 2 (granting)"]

    changed = {**rows[0], "before": ["something-else"]}
    assert store.apply([changed]) == ["domain_enrollments 1 role_ids"]
    assert get(store, DomainEnrollment, 1).role_ids == ["old-reader"]


def test_trusts_of_lent_volumes_are_known(store):
    values = {"source_project_id": "p", "next_at": datetime(2026, 12, 26)}
    add(store, GpuVolumeLoanAccess(loan_id="a", trust_id="t", **values), GpuVolumeLoanAccess(loan_id="b", **values))
    assert store.loan_trusts() == {"t"}


@pytest.mark.parametrize("arguments", [["--apply"], ["--rollback"]])
def test_the_command_does_not_write_without_a_snapshot_file(arguments, monkeypatch):
    monkeypatch.setattr(retire_project_roles, "run", lambda *_: pytest.fail("must not start"))
    with pytest.raises(SystemExit) as stopped:
        retire_project_roles.main(arguments)
    assert stopped.value.code == 2


def test_the_command_explains_failures_without_quoting_requests(monkeypatch, capsys):
    from app.services.retired_role_migration import Refused

    for error, code, shown in (
        (Refused("finish it first"), 3, "REFUSED: finish it first"),
        (RuntimeError("Keystone answered 503 to GET /roles"), 1, "Keystone answered 503 to GET /roles"),
        (ValueError("X-Auth-Token: do-not-show"), 1, "FAILED (ValueError)"),
    ):

        def run(*_, error=error):
            raise error

        monkeypatch.setattr(retire_project_roles, "run", run)
        assert retire_project_roles.main([]) == code
        output = capsys.readouterr().out
        assert shown in output and "do-not-show" not in output
