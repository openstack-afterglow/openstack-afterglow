"""Afterglow rows that name a role by ID, for ``retired_role_migration``.

Invitations keep the roles they will give, and enrolment journals the roles they gave, as Keystone
IDs. An ID of a deleted role means nothing, so the IDs move to the new roles before the deletion.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.models.account_spaces import PersonalProjectIntent
from app.models.db import GpuResidentInstance
from app.models.domain_iam import DomainEnrollment
from app.models.gpu_resident_volume import GpuVolumeLoanAccess
from app.services.retired_role_migration import replace_ids

# Table name -> model, its key and the columns with role IDs.
_TABLES = {
    "domain_enrollments": (DomainEnrollment, "id", ("role_ids", "added_role_ids", "added_grants")),
    "personal_project_intents": (PersonalProjectIntent, "token_hash", ("added_grants",)),
}
# States in which no request or worker is in the middle of using the row.
_AT_REST = frozenset(
    {
        *("accepted", "cancelled", "revoked", "failed"),
        *("pending", "delivery_pending", "delivery_failed", "deferred", "project_ready", "grant_ready"),
    }
)


class Store:
    """Synchronous face of the database for the command; one event loop owns the connections."""

    def __init__(self, factory, runner: asyncio.Runner):
        self.factory, self.runner = factory, runner

    def loan_trusts(self):
        return self.runner.run(self._loan_trusts())

    def plan(self, mapping):
        """Rows to change as ``{table, key, column, before, after}`` and rows that are in use now."""
        return self.runner.run(self._plan(mapping))

    def apply(self, rows):
        """Change rows that still hold ``before``; returns the others."""
        return self.runner.run(self._apply(rows))

    async def _loan_trusts(self):
        async with self.factory() as session:
            found = [
                *(await session.scalars(select(GpuVolumeLoanAccess.trust_id))),
                *(await session.scalars(select(GpuResidentInstance.trust_id))),
            ]
        return frozenset(trust for trust in found if trust)

    async def _plan(self, mapping):
        rows, running = [], []
        async with self.factory() as session:
            for table, (model, key, columns) in _TABLES.items():
                for row in await session.scalars(select(model)):
                    for column in columns:
                        before = getattr(row, column)
                        after = replace_ids(before, mapping)
                        if after == before:
                            continue
                        name = {"table": table, "key": getattr(row, key), "column": column}
                        if row.status not in _AT_REST:
                            running.append(f"{table} {getattr(row, key)} ({row.status})")
                        rows.append({**name, "before": before, "after": after})
        return rows, sorted(set(running))

    async def _apply(self, rows):
        skipped = []
        async with self.factory() as session, session.begin():
            for row in rows:
                model, key, _ = _TABLES[row["table"]]
                query = select(model).where(getattr(model, key) == row["key"]).with_for_update()
                found = await session.scalar(query)
                current = getattr(found, row["column"], None)
                if current == row["after"]:
                    continue
                if found is None or current != row["before"]:
                    skipped.append(f"{row['table']} {row['key']} {row['column']}")
                    continue
                setattr(found, row["column"], row["after"])
        return skipped
