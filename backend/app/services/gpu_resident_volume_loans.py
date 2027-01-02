"""Use a volume of the caller's current project. One of another project is borrowed, one of
the instance's own project is attached directly. The request project comes from authenticated scope, never the body."""

import logging
import re
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from openstack.exceptions import HttpException, ResourceNotFound
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import get_session_factory
from app.models.db import GpuReservation
from app.models.gpu_resident_volume import GpuResidentVolume as OwnedVolume
from app.models.gpu_resident_volume import GpuResidentVolumeLoan as Loan
from app.models.gpu_shared_volume import GpuSharedVolumeMember as SharedMember
from app.services import (
    cinder,
    cluster_filesystem,
    domain_scope,
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_packages,
    identity_roles,
    project_service,
    volume_transfers,
)
from app.services import gpu_reservations as base
from app.services import gpu_resident_volume_loan_access as source_access
from app.services import gpu_resident_volumes as owned
from app.services.cache import invalidate
from app.services.gpu_resident_volume_loan_access import Refused, connection, prove_scope  # noqa: F401 — worker API
from app.services.service_permissions import PROJECT_WRITE_ROLE_NAMES
from app.services.work_dispatcher import run_native

LOG = logging.getLogger(__name__)
PREFIX = "gpu_volume_loan_"
TAG = "afterglow_booking_loan"  # On a volume created for a booking: the loan that may format it.
MAX_USER_LOANS = 4
RETURN_PROBLEMS = ("busy", "return_quota", "return_blocked", "unmount_blocked", "volume_missing")


def error(status, code):
    return owned.public(HTTPException(status, PREFIX + code))


def link_name(name, volume_id, taken):
    """The volume's name as a file name in ~/data; /mnt paths and shells need plain ASCII."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", name or "").strip("-._")[:38].rstrip("-._")
    if base and base not in taken:
        return base
    return f"{(base or 'volume')[:29]}-{volume_id[:8]}"


def dto(row):
    in_use = row.step == "mounted" and not row.release_requested
    return {
        "id": row.id,
        "volume_id": row.volume_id,
        "name": row.name,
        "size_gb": row.size_gb,
        "source_project_id": row.source_project_id,
        "mount_path": row.mount_path if in_use else None,
        "home_path": owned.home_path(row) if in_use else None,
        # The volume already belongs to the instance's project and never changes hands.
        "direct": row.source_project_id == row.project_id,
        # Created for this booking; formatted once, when it is first mounted.
        "initialize": row.initialize,
        "step": row.step,
        "release_requested": row.release_requested,
        "last_error_code": row.last_error_code,
    }


async def source_write(domain_id, project_id, user_id):
    await run_native(domain_scope.assert_project_domain, domain_id, project_id)
    access = await project_service.get_project_access(project_id, user_id)
    if not PROJECT_WRITE_ROLE_NAMES.intersection(access["roles"]):
        raise Refused("permission")
    return access["roles"]


def scoped_volume(conn, volume_id, project_id):
    volume = conn.block_storage.get_volume(volume_id)
    field = volume_transfers.field
    if field(volume, "id") != volume_id:
        raise Refused("identity")
    explicit = [field(volume, name) for name in ("project_id", "os-vol-tenant-attr:tenant_id")]
    if any(owner is not None and owner != project_id for owner in explicit):
        raise Refused("not_found")
    if not any(explicit) and not any(
        field(candidate, "id") == volume_id for candidate in conn.block_storage.volumes(all_projects=False)
    ):
        raise Refused("not_found")
    return volume


def eligibility(conn, volume, *, moves=True):
    """Refuse an unsuitable volume. Encryption and snapshots only stand in the way of a transfer."""
    field = volume_transfers.field
    if field(volume, "status") == "awaiting-transfer":
        raise Refused("pending_transfer")
    if field(volume, "attachments") != []:
        raise Refused("attached")
    if field(volume, "status") != "available":
        raise Refused("unavailable")
    checks = [("is_bootable", "bootable"), ("is_multiattach", "multiattach")]
    if moves:
        checks.append(("is_encrypted", "encrypted"))
    for prop, code in checks:
        if field(volume, prop) is not False:
            raise Refused(code)
    if any(item["volume_id"] == volume.id for item in cinder.list_volume_transfers(conn)):
        raise Refused("pending_transfer")
    # Exclude snapshots, rather than depending on negotiated transfer microversion
    # or accidentally moving snapshot ownership. Never request no_snapshots=True.
    if moves and any(True for _ in conn.block_storage.snapshots(all_projects=False, volume_id=volume.id)):
        raise Refused("snapshots")
    if type(volume.size) is not int or not 1 <= volume.size <= 2_147_483_647:
        raise Refused("unavailable")


def return_quota(conn, project_id):
    # Lending frees exactly what the return needs, unless the project is already over its limit.
    quota = cinder.get_volume_quota(conn, project_id, strict=True)
    if any(0 <= quota[key]["limit"] < quota[key]["in_use"] for key in ("volumes", "gigabytes")):
        raise Refused("source_quota")


async def list_loans(principal, resident_id):
    source, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        resident = await owned._resident(session, domain, resident_id)
        query = select(Loan).where(Loan.resident_id == resident_id, Loan.domain_id == domain)
        if not manager:
            # Show a loan whichever project is selected; it left its source project.
            query = query.where(Loan.user_id == user)
        rows = list(await session.scalars(query.order_by(Loan.created_at.desc()).limit(40)))
        # Never hide an unresolved return, even if there are many historical rows.
        active_query = query.where(Loan.active_volume_id.is_not(None)).order_by(Loan.created_at.desc())
        active = list(await session.scalars(active_query))
        can_borrow = resident.status == "ready" and bool(
            await owned._booking(session, resident, user, base._db_time(base._clock()))
        )
        return {
            "loans": [
                dict(dto(row), is_owner=row.user_id == user)
                for row in active + [row for row in rows if not row.active_volume_id][:5]
            ],
            "can_borrow": can_borrow,
            # Attach directly or borrow; the project itself is named to managers only.
            "same_project": source == resident.project_id,
            # Whether multiattach volumes can be used here; see cluster_filesystem.
            "shared_writes": cluster_filesystem.current() is not None,
        }


def _refusal(exc):
    return error(403 if str(exc) == "permission" else 404 if str(exc) == "not_found" else 409, str(exc))


async def _destination(domain, source, resident_id, accept_transfer):
    """Whether the volume has to change projects.

    Attaching across projects would need an administrator token that bypasses the rules of both, so it is never done.
    """
    async with base._storage() as session:
        resident = await owned._resident(session, domain, resident_id)
        gpu_resident_capabilities.require(resident, "volumes")
        moves = resident.project_id != source
    if moves and not accept_transfer:
        raise error(409, "transfer_consent")  # Ownership never changes without the user's explicit agreement.
    return moves


async def _hand_over(principal, resident_id, volume_id, source, name, size, *, new):
    return await cluster_filesystem.current().attach(
        cluster_filesystem.Attachment(principal, resident_id, volume_id, source, name, size, new)
    )


async def _delegate(principal, identifier, source, domain, user, roles, check):
    """Prove the way back while the volume is still at home, or does not exist yet."""
    try:
        await source_access.delegate(
            principal, identifier, project_id=source, domain_id=domain, user_id=user, roles=roles, check=check
        )
    except Exception as exc:
        LOG.warning("Volume loan return path unavailable (project=%s, type=%s)", source, type(exc).__name__)
        await source_access.forget(identifier)
        raise error(503, "return_unavailable") from None


async def _forget_list(project_id):
    try:
        await invalidate(f"afterglow:cinder:{project_id}:volumes*")
    except Exception:
        LOG.warning("Volume list refresh failed (project=%s)", project_id)


@identity_roles._complete_mutation
async def borrow(principal, resident_id, volume_id, *, accept_transfer=False):
    source, domain, user = gpu_resident._scope(principal)
    moves = await _destination(domain, source, resident_id, accept_transfer)
    try:
        roles = await source_write(domain, source, user)

        # The caller must see this exact volume themselves, even if a credential
        # with wider operator visibility later executes the durable journal.
        def inspect_caller():
            with volume_transfers.caller_connection(principal) as conn:
                prove_scope(conn, source, domain)
                volume = scoped_volume(conn, volume_id, source)
                if cluster_filesystem.current() and volume_transfers.field(volume, "is_multiattach") is True:
                    return volume
                eligibility(conn, volume, moves=moves)
                if moves:
                    return_quota(conn, source)
                return volume

        volume = await run_native(inspect_caller)
        await volume_transfers.assert_unmanaged(volume, source)
    except Refused as exc:
        raise _refusal(exc) from None
    except ResourceNotFound:
        raise error(404, "not_found") from None
    except volume_transfers.TransferError as exc:
        raise error(exc.status_code, "managed" if exc.status_code == 409 else "source_unavailable") from None
    except HTTPException as exc:
        raise error(403 if exc.status_code in (403, 404) else 503, "source_unavailable") from None
    except Exception:
        raise error(503, "source_unavailable") from None

    if volume_transfers.field(volume, "is_multiattach") is True:
        return await _hand_over(
            principal, resident_id, volume_id, source, volume.name or volume_id, volume.size, new=False
        )
    identifier = str(uuid4())
    if not moves:
        return await _record(resident_id, source, domain, user, volume_id, volume, identifier, moves)
    await _delegate(
        principal, identifier, source, domain, user, roles, lambda conn: scoped_volume(conn, volume_id, source)
    )
    try:
        return await _record(resident_id, source, domain, user, volume_id, volume, identifier, moves)
    except BaseException:
        await source_access.forget(identifier)
        raise


@identity_roles._complete_mutation
async def create(principal, resident_id, name, size, *, multiattach=False, accept_transfer=False):
    """Make a volume in the caller's own project and use it in the running booking.

    It stays an ordinary volume of that project. The loan only remembers that Afterglow made it, which is what lets
    the guest format it once, after the guest itself found the disk blank.
    """
    source, domain, user = gpu_resident._scope(principal)
    moves = await _destination(domain, source, resident_id, accept_transfer)
    if multiattach and cluster_filesystem.current() is None:
        raise error(409, "cluster_filesystem_required")
    identifier = str(uuid4())

    def check_quota():
        with volume_transfers.caller_connection(principal) as conn:
            prove_scope(conn, source, domain)
            if cinder.exceeds_quota(cinder.get_volume_quota(conn, source, strict=True), size):
                raise Refused("project_quota")

    try:
        roles = await source_write(domain, source, user)
        await run_native(check_quota)
    except Refused as exc:
        raise _refusal(exc) from None
    except HTTPException as exc:
        raise error(403 if exc.status_code in (403, 404) else 503, "source_unavailable") from None
    except Exception:
        raise error(503, "source_unavailable") from None
    async with base._storage() as session:  # Refuse before anything is created; _record checks this again.
        await _admit(session, resident_id, source, domain, user, size, moves)

    delegated = moves and not multiattach
    if delegated:
        await _delegate(
            principal, identifier, source, domain, user, roles, lambda conn: prove_scope(conn, source, domain)
        )
    kwargs = {"volume_type": get_settings().gpu_resident_shared_volume_type} if multiattach else {}

    def make():
        with volume_transfers.caller_connection(principal) as conn:
            prove_scope(conn, source, domain)
            volume = conn.block_storage.create_volume(name=name, size=size, metadata={TAG: identifier}, **kwargs)
            return volume_transfers.provider_uuid({"id": volume.id}, "id"), volume_transfers.field(
                volume, "is_multiattach"
            )

    try:
        volume_id, shared = await run_native(make)
    except BaseException as exc:
        if delegated:
            await source_access.forget(identifier)
        if not isinstance(exc, Exception):
            raise
        status = exc.status_code if isinstance(exc, HttpException) else None
        if status == 413:
            raise error(409, "project_quota") from None
        if status in (400, 404) and multiattach:
            raise error(409, "multiattach_type") from None
        if status in (400, 401, 403, 404, 409):
            raise error(403 if status in (401, 403) else 409, "create_refused") from None
        # The answer was lost: the volume may exist in the project, empty and unattached. Never create a second one.
        raise error(503, "create_unconfirmed") from None
    await _forget_list(source)
    try:
        if multiattach:
            if shared is not True:
                raise Refused("multiattach_type")
            return await _hand_over(principal, resident_id, volume_id, source, name, size, new=True)
        volume = SimpleNamespace(name=name, size=size)
        return await _record(resident_id, source, domain, user, volume_id, volume, identifier, moves, new=True)
    except BaseException as exc:
        if delegated:
            await source_access.forget(identifier)
        if not isinstance(exc, Exception):
            raise
        LOG.warning("Volume created but not attached (resident=%s, type=%s)", resident_id, type(exc).__name__)
        # The booking may have ended meanwhile. The empty volume stays where the user can see and delete it.
        raise error(409, "created_not_attached") from None


async def _admit(session, resident_id, source, domain, user, size, moves):
    """Lock the instance and check everything about it, the booking and the limits, but not the volume."""
    await base._lock_profiles(session, domain, {gpu_resident._resident_lock(resident_id)})
    resident = await owned._resident(session, domain, resident_id, lock=True)
    if moves == (source == resident.project_id):
        raise owned.error(409, "resident_unavailable")
    if resident.status != "ready" or not resident.trust_id or not resident.ssh_host_key:
        raise owned.error(409, "resident_unavailable")
    await gpu_resident_packages.assert_idle(session, resident_id)
    await base._lock_profiles(session, domain, {f"volume-project:{resident.project_id}"})
    now = base._db_time(base._clock())
    booking = await session.scalar(
        select(GpuReservation)
        .where(
            GpuReservation.resident_id == resident_id,
            GpuReservation.domain_id == domain,
            GpuReservation.user_id == user,
            GpuReservation.status == "active",
            GpuReservation.mode == "resident",
            GpuReservation.starts_at <= now,
            GpuReservation.ends_at > now,
            GpuReservation.access_user.is_not(None),
        )
        .order_by(GpuReservation.ends_at.desc(), GpuReservation.reservation_id)
        .limit(1)
        .with_for_update()
    )
    if not booking:
        raise owned.error(409, "active_booking_required")
    paths = list(
        await session.scalars(
            select(Loan.mount_path).where(
                Loan.resident_id == resident_id, Loan.user_id == user, Loan.active_volume_id.is_not(None)
            )
        )
    )
    if len(paths) >= MAX_USER_LOANS:
        raise error(409, "count_limit")
    if moves:
        await owned._check_quota(session, resident, size)
    return resident, booking, paths, now


async def _record(resident_id, source, domain, user, volume_id, volume, identifier, moves, *, new=False):
    async with base._storage() as session:
        resident, booking, paths, now = await _admit(session, resident_id, source, domain, user, volume.size, moves)
        from app.services.gpu_shared_volumes import is_shared

        if await session.scalar(select(OwnedVolume.id).where(OwnedVolume.volume_id == volume_id)) or await is_shared(
            session, volume_id
        ):
            raise error(409, "managed")
        if await session.scalar(select(Loan.id).where(Loan.active_volume_id == volume_id)):
            raise error(409, "already_borrowed")
        names = select(OwnedVolume.name).where(OwnedVolume.resident_id == resident_id, OwnedVolume.user_id == user)
        paths += await session.scalars(
            select(SharedMember.mount_path).where(
                SharedMember.resident_id == resident_id, SharedMember.access_user == booking.access_user
            )
        )
        taken = {path.rsplit("/", 1)[1] for path in paths} | set(await session.scalars(names))
        leaf = link_name(volume.name, volume_id, taken)
        row = Loan(
            id=identifier,
            resident_id=resident_id,
            reservation_id=booking.reservation_id,
            domain_id=domain,
            project_id=resident.project_id,
            source_project_id=source,
            user_id=user,
            access_user=booking.access_user,
            name=(volume.name or volume_id)[:255],
            size_gb=volume.size,
            volume_id=volume_id,
            active_volume_id=volume_id,
            mount_path=f"/mnt/afterglow/{booking.access_user}/loan-{identifier}/{leaf}",
            step="new" if new else "out_create" if moves else "attach",
            initialize=new,
            created_at=now,
            step_at=now,
            next_at=now,
        )
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:
            raise error(409, "already_borrowed") from None
        return dict(dto(row), is_owner=True)


async def release(principal, resident_id, loan_id):
    """Give the volume back; repeating it retries a delayed return immediately."""
    _, domain, user = gpu_resident._scope(principal)
    manager = await domain_scope.principal_is_domain_manager(principal)
    async with base._storage() as session:
        row = await session.get(Loan, loan_id, with_for_update=True)
        if (
            not row
            or (row.resident_id, row.domain_id) != (resident_id, domain)
            or (row.user_id != user and not manager)
        ):
            raise error(404, "not_found")
        if row.active_volume_id:
            row.release_requested = True
            row.next_at = base._db_time(base._clock())
            await session.commit()
        return dict(dto(row), is_owner=row.user_id == user)


async def assert_not_borrowed(volume_id):
    """Block Afterglow's other volume changes while a loan is unresolved.

    These callers are the general volume and instance screens, which show the
    server's sentence as it is, so this is not a code like the loan API's.
    """
    factory = get_session_factory()
    if factory is None:
        return  # Loans cannot exist without the database.
    try:
        async with factory() as session:
            from app.services.gpu_shared_volumes import is_shared

            active = await session.scalar(select(Loan.id).where(Loan.active_volume_id == volume_id).limit(1))
            shared = await is_shared(session, volume_id)
    except Exception:
        raise HTTPException(503, "볼륨 대여 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요") from None
    if active:
        raise HTTPException(409, "상주 인스턴스가 빌려 쓰는 볼륨입니다. 반환이 끝난 뒤 다시 시도하세요")
    if shared:
        raise HTTPException(
            409, "여러 상주 인스턴스가 함께 쓰는 공유 볼륨입니다. 고성능 컴퓨팅 예약 화면에서 관리하세요"
        )


async def borrowed_volume_ids(project_id):
    """Volumes this project only holds on loan, and those that several instances share; a ledger failure stops the caller."""
    factory = get_session_factory()
    if factory is None:
        return set()
    from app.models.gpu_shared_volume import GpuSharedVolume as Shared

    async with factory() as session:
        query = select(Loan.active_volume_id).where(Loan.project_id == project_id, Loan.active_volume_id.is_not(None))
        shared = select(Shared.volume_id).where(Shared.project_id == project_id, Shared.volume_id.is_not(None))
        return {*await session.scalars(query), *await session.scalars(shared)}


async def lent_volumes(project_id):
    """Extra rows for a project deletion report.

    A project that lent a volume looks empty, but deleting it would leave the
    volume without a project to return to. Any row here blocks the deletion.
    """
    factory = get_session_factory()
    if factory is None:
        return []
    row = {"kind": "lent_volumes", "service": "volume", "samples": []}
    try:
        async with factory() as session:
            query = select(Loan.volume_id, Loan.name).where(
                Loan.source_project_id == project_id, Loan.active_volume_id.is_not(None)
            )
            lent = (await session.execute(query.order_by(Loan.created_at))).all()
    except Exception:
        return [dict(row, status="unavailable", count=None, reason="ledger_unavailable")]
    if not lent:
        return []
    samples = [{"id": volume_id, "name": name} for volume_id, name in lent[:5]]
    return [dict(row, status="ok", count=len(lent), samples=samples, reason=None)]


async def delayed_returns():
    factory = get_session_factory()
    if factory is None:
        return 0
    async with factory() as session:
        return await session.scalar(
            select(func.count())
            .select_from(Loan)
            .where(
                Loan.active_volume_id.is_not(None),
                Loan.last_error_code.in_([PREFIX + code for code in RETURN_PROBLEMS]),
            )
        )
