"""Acting in the project a borrowed volume came from, without standing access to it.

Afterglow's service account has no role on projects users create, so Keystone
refuses it a token for them. The borrower therefore delegates the source project
through a Keystone trust that lives as long as the loan. A trust ends with the
borrower's own role or account; only then does the worker give the service account
the ``member`` role for a single step and take it away again.

Every trust and role is recorded before it is relied on, so ``cleanup`` can finish
after a crash. The role is not the normal path: a Personal project treats any
second member as tampering and would refuse its owner while the role is present.
"""

import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_resident_volume import GpuVolumeLoanAccess as Access
from app.services import gpu_reservations as base
from app.services import gpu_resident, identity_roles, keystone, project_service, volume_transfers
from app.services.service_permissions import PROJECT_WRITE_ROLE_NAMES
from app.services.work_dispatcher import (
    DispatcherUnavailable,
    checkpoint,
    close_connection,
    open_connection,
    run_native,
)

LOG = logging.getLogger(__name__)
UNCLAIMED = timedelta(minutes=10)  # A request that dies between its trust and its loan leaves the row this long.
RETRY = timedelta(minutes=5)


class Refused(Exception):
    """Only static, local codes may enter this boundary."""


class Unavailable(Exception):
    """Keystone refuses every way into the source project."""


@asynccontextmanager
async def connection(factory, *args):
    conn = await open_connection(factory, *args)
    try:
        yield conn
    finally:
        await close_connection(conn)  # Unfenced, like the resident connection.


def prove_scope(conn, project_id, domain_id):
    # Authenticate the actual SDK session, not just the requested constructor scope.
    access = conn.session.auth.get_access(conn.session)
    if access.project_id != project_id or access.project_domain_id != domain_id:
        raise Refused("identity")


async def _open(factory, target, project_id, domain_id):
    """A proven connection, or None when Keystone definitely refuses it. Outages raise."""
    conn = await open_connection(factory, target)
    try:
        await run_native(prove_scope, conn, project_id, domain_id)
    except BaseException as exc:
        await close_connection(conn)
        status = getattr(exc, "http_status", None) or getattr(exc, "status_code", None)
        if status in (401, 403, 404):
            return None
        raise
    return conn


def _member_role_id(catalog):
    matches = [role["id"] for role in catalog if role["name"] == "member" and role["domain_id"] is None]
    if len(matches) != 1:
        raise Unavailable
    return matches[0]


async def delegate(principal, loan_id, *, project_id, domain_id, user_id, roles, check):
    """Record a trust from the borrower and prove it works before anything can depend on it."""
    # The fallback needs this role; find out now rather than when the volume must go home.
    _member_role_id(await project_service._provider_call(identity_roles._trusted_catalog))
    names = ["member"] if "member" in roles else ["admin"]
    trustee_id = await run_native(keystone.service_user_id)

    def create():
        with volume_transfers.caller_connection(principal) as conn:
            return gpu_resident._create_trust_sync(conn, user_id, trustee_id, project_id, names)

    trust_id = await run_native(create)
    try:
        async with base._storage() as session:
            session.add(
                Access(
                    loan_id=loan_id,
                    source_project_id=project_id,
                    trust_id=trust_id,
                    next_at=base._db_time(base._clock() + UNCLAIMED),
                )
            )
            await session.commit()
    except BaseException:
        await gpu_resident._delete_trust(trust_id)
        raise
    conn = await _open(keystone.get_trust_connection, trust_id, project_id, domain_id)
    if conn is None:
        raise Unavailable
    try:
        await run_native(check, conn)
    finally:
        await close_connection(conn)


async def forget(loan_id):
    """Undo ``delegate`` for a loan that was not made; ``cleanup`` retries a failure."""
    try:
        await _settle(loan_id)
    except Exception as exc:
        LOG.warning("Volume loan delegation cleanup deferred (loan=%s, type=%s)", loan_id, type(exc).__name__)


@asynccontextmanager
async def source_connection(row, *, fallback):
    """Service-account connection to the loan's source project.

    ``fallback`` is false only while nothing has been sent: a volume must not leave
    through a trust that already failed. Loans without a trust predate delegation.
    """
    async with base._storage() as session:
        access = await session.get(Access, row.id)
    trust_id = access.trust_id if access else None
    conn = None
    if trust_id:
        conn = await _open(keystone.get_trust_connection, trust_id, row.source_project_id, row.domain_id)
        if conn is None and not fallback:
            raise Unavailable
    if conn is not None:
        try:
            yield conn
        finally:
            await close_connection(conn)
        return
    try:
        await _grant_role(row)
        conn = await _open(
            keystone.get_admin_connection_for_project, row.source_project_id, row.source_project_id, row.domain_id
        )
        if conn is None:
            raise Unavailable
        try:
            yield conn
        finally:
            await close_connection(conn)
    finally:
        try:
            await _release_role(row.id)
        except Exception as exc:  # Recorded: cleanup() repeats it. Never hide the step's own outcome.
            LOG.warning("Volume loan role removal deferred (loan=%s, type=%s)", row.id, type(exc).__name__)


async def _holders(session, project_id):
    query = select(Access.loan_id).where(Access.source_project_id == project_id, Access.role_id.is_not(None))
    return set(await session.scalars(query))


async def _grant_role(row):
    await checkpoint()
    user_id = await project_service._provider_call(keystone.service_user_id)
    # The identity graph lock also serializes loans that share a source project.
    async with project_service._membership_write(row.source_project_id) as (lease, ks, catalog, effective, direct):
        held = project_service._expanded_role_ids(effective, catalog, user_id)
        writable = any(role["id"] in held and role["name"] in PROJECT_WRITE_ROLE_NAMES for role in catalog)
        member = _member_role_id(catalog)
        async with base._storage() as session:
            if writable and not await _holders(session, row.source_project_id):
                return  # A standing role an operator gave; it is not ours to remove.
            access = await session.get(Access, row.id, with_for_update=True)
            if access is None:
                access = Access(loan_id=row.id, source_project_id=row.source_project_id)
                session.add(access)
            access.role_id = member
            access.next_at = base._db_time(base._clock())
            await session.commit()  # Before the grant, so a crash cannot leave an unknown role.
        if member not in project_service._direct_ids(direct, user_id):
            await identity_roles._write(lease, ks.roles.grant, member, user=user_id, project=row.source_project_id)


async def _release_role(loan_id):
    async with base._storage() as session:
        access = await session.get(Access, loan_id)
    if access is None or access.role_id is None:
        return
    project_id, role_id = access.source_project_id, access.role_id
    user_id = await project_service._provider_call(keystone.service_user_id)
    async with project_service._membership_write(project_id) as (lease, ks, _, _, direct):
        async with base._storage() as session:
            shared = await _holders(session, project_id) - {loan_id}
        if not shared and role_id in project_service._direct_ids(direct, user_id):
            try:
                await identity_roles._write(lease, ks.roles.revoke, role_id, user=user_id, project=project_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
        async with base._storage() as session:
            access = await session.get(Access, loan_id, with_for_update=True)
            if access is not None:
                access.role_id = None
                await session.commit()


async def _settle(loan_id):
    await _release_role(loan_id)
    async with base._storage() as session:
        access = await session.get(Access, loan_id)
    if access is None:
        return
    if access.trust_id:
        try:
            await project_service._provider_call(gpu_resident._delete_trust_sync, access.trust_id)
        except HTTPException as exc:
            if exc.status_code != 404:  # Already gone, for example with the borrower's account.
                raise
    async with base._storage() as session:
        access = await session.get(Access, loan_id, with_for_update=True)
        if access is not None:
            await session.delete(access)
            await session.commit()


async def cleanup(now):
    """Remove what finished loans, abandoned requests and interrupted steps left behind.

    Runs in the loan worker between steps, when no step is using a role.
    """
    async with base._storage() as session:
        query = (
            select(Access.loan_id, Loan.active_volume_id)
            .outerjoin(Loan, Loan.id == Access.loan_id)
            .where(
                Access.next_at <= base._db_time(now),
                or_(Access.role_id.is_not(None), Loan.active_volume_id.is_(None)),
            )
            .order_by(Access.next_at)
            .limit(16)
        )
        work = (await session.execute(query)).all()
    for loan_id, active_volume_id in work:
        await checkpoint()
        try:
            # The trust stays for as long as the volume is away.
            await (_release_role if active_volume_id else _settle)(loan_id)
        except DispatcherUnavailable:
            raise
        except Exception as exc:
            LOG.warning("Volume loan access cleanup failed (loan=%s, type=%s)", loan_id, type(exc).__name__)
            async with base._storage() as session:
                access = await session.get(Access, loan_id, with_for_update=True)
                if access is not None:
                    access.next_at = base._db_time(now + RETRY)
                    await session.commit()
