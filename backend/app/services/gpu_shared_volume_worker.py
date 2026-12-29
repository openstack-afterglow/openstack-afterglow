"""Reconcile shared volumes: one durable step per row and tick, without waiting for providers or guests.

The order that keeps the file system whole: an instance mounts only after every other member that may have the volume
mounted has confirmed a list with this instance in it; a volume is formatted while it has a single member; and it is
detached only after the guest reported the unmount, or while the server is off.

Every member gets the same list of numbers and addresses, because the kernel refuses a member whose list differs. The
addresses are the fixed ones that Neutron shows, all in one subnet per project; see gpu_shared_volume_network.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from openstack.exceptions import HttpException, ResourceNotFound
from sqlalchemy import and_, or_, select

from app.config import get_settings
from app.models.db import GpuReservation, GpuResidentInstance
from app.models.gpu_shared_volume import GpuSharedVolume as Volume
from app.models.gpu_shared_volume import GpuSharedVolumeMember as Member
from app.models.gpu_shared_volume import GpuSharedVolumeNode as Node
from app.services import gpu_booking_access_window as access_window
from app.services import gpu_reservations as base
from app.services import (
    gpu_resident,
    gpu_resident_capabilities,
    gpu_resident_packages,
    gpu_resident_ssh,
    gpu_shared_volume_guest,
    gpu_shared_volume_network,
    mail_delivery,
    nova,
    space_policy,
)
from app.services import gpu_shared_volumes as shared
from app.services.gpu_shared_volumes import LEFT, PREFIX
from app.services.work_dispatcher import DispatcherUnavailable, checkpoint, run_native

LOG = logging.getLogger(__name__)
TAG = "afterglow_gpu_shared_volume_id"
SETTLE = timedelta(minutes=2)
TIMEOUT = timedelta(minutes=35)
PREPARE_TIMEOUT = timedelta(minutes=60)
RESTART_TIMEOUT = timedelta(minutes=15)
CHECK_EVERY = timedelta(minutes=3)
RETRY_EVERY = timedelta(minutes=1)
# A list or a rule can be on its way while a member mounts. Longer than CHECK_EVERY, which repairs the rules.
JOIN_PATIENCE = timedelta(minutes=5)
# Longer than the 30 minutes after which the members recover the journal of an instance that disappeared.
RETIRE_AFTER = timedelta(hours=1)
NOT_ATTACHED = (LEFT, "wait")
MAY_BE_MOUNTED = ("mount", "mounted", "unmount")
PREPARE_ERRORS = {
    81: "unsupported_system",
    82: "install_failed",
    83: "kernel_needed",
    84: "no_kernel",
    85: "driver_mismatch",
    86: "restart_failed",
}
# Reasons on the instance: 87 and 89 need a new preparation, the addresses are checked again every minute.
NODE_ERRORS = {
    87: "not_prepared",
    89: "not_prepared",
    92: "address_missing",
    93: "address_pending",
}
MOUNT_ERRORS = {
    **NODE_ERRORS,
    77: "identity",
    79: "not_ours",
    90: "unknown_member",
    91: "no_connection",
    94: "address_table",
}


class Stop(Exception):
    """A stable user-facing code without provider or guest output."""


@dataclass
class Work:
    """One consistent reading of the journal."""

    nodes: list
    residents: dict
    volumes: dict
    members: list
    bookings: set
    closing: set
    changing: set

    def project_nodes(self, project_id):
        return [node for node in self.nodes if node.project_id == project_id]

    def node(self, resident_id):
        return next((node for node in self.nodes if node.resident_id == resident_id), None)

    def others(self, member):
        return [
            row
            for row in self.members
            if row.shared_id == member.shared_id and row.id != member.id and row.step != LEFT
        ]


async def _save(model, row, now, step=None, *, status="working", error=None, delete=False, **values):
    """Compare and swap on the revision. False: another worker or a request was first; look again next time."""
    await checkpoint()
    async with base._storage() as session:
        current = await session.get(model, row.id, with_for_update=True)
        if current is None or current.revision != row.revision:
            return False
        for name, value in values.items():
            setattr(current, name, value)
        if delete:
            await session.delete(current)
        elif step:
            current.advance(step, now, status=status, error=error)
        else:
            current.updated_at = base._db_time(now)
            if error is not None:
                current.last_error_code = error
        await session.commit()
        for name in ("revision", "step", "status", "step_at", "last_error_code"):
            setattr(row, name, getattr(current, name))
        return True


def _age(row, now):
    return base._db_time(now) - row.step_at


def _name(row):
    return f"afterglow-shared-volume-{row.id}"


def _lookup(conn, row):
    storage = conn.block_storage
    if row.volume_id:
        try:
            volume = storage.get_volume(row.volume_id)
        except ResourceNotFound:
            return None
        listed = volume.project_id is not None or any(
            item.id == volume.id for item in storage.volumes(name=_name(row), all_projects=False)
        )
    else:
        matches = [item for item in storage.volumes(name=_name(row), all_projects=False) if item.name == _name(row)]
        if not matches:
            return None
        if len(matches) != 1:
            raise Stop("identity")
        volume, listed = matches[0], True
    if (
        not listed
        or volume.project_id not in (None, row.project_id)
        or volume.name != _name(row)
        or not isinstance(volume.metadata, dict)
        or volume.metadata.get(TAG) != row.id
        or str(UUID(volume.id)) != volume.id
        or volume.size != row.size_gb
    ):
        raise Stop("identity")
    return volume


def _definite(exc):
    # 408, 409 and 5xx are ambiguous; the next observation decides.
    return isinstance(exc, HttpException) and exc.status_code in (400, 401, 403, 404, 413, 422, 429)


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------


async def _tell_bookings(resident, bookings):
    for booking in bookings:
        try:
            await mail_delivery.enqueue_notification(
                user_id=booking.user_id,
                project_id=booking.project_id,
                event_key=f"gpu-shared-volume-restart:{booking.reservation_id}",
                subject="상주 인스턴스 재시작",
                body=(
                    f"관리자가 공유 볼륨을 준비하려고 상주 인스턴스 '{resident.name}'를 재시작합니다.\n"
                    "실행 중인 작업은 종료됩니다. 재시작이 끝나면 같은 계정으로 다시 접속할 수 있습니다."
                ),
            )
        except DispatcherUnavailable:
            raise
        except Exception:
            LOG.warning("Shared volume restart notice unavailable (reservation=%s)", booking.reservation_id)


async def _prepare(node, resident, work, now):
    if not gpu_resident_capabilities.capabilities(resident)["shared_volumes"]:
        # Requests are refused already. A preparation may install a kernel and restart, so it is refused here again.
        raise Stop("resident_unavailable")
    if node.step == "restart":
        async with base._storage() as session:
            bookings = await shared.interrupted_bookings(session, resident.resident_id, base._db_time(now))
            if await session.scalar(
                select(Member.id).where(Member.resident_id == node.resident_id, Member.step != LEFT).limit(1)
            ):
                raise Stop("in_use")
        if not {row.reservation_id for row in bookings} <= set(node.confirmed_ids or []):
            raise Stop("booking_started")
        # Recorded before the restart: a repeated step only waits, it never restarts a second time.
        if not await _save(Node, node, now, "restart_wait"):
            return
        await _tell_bookings(resident, bookings)
        if await gpu_shared_volume_guest.reboot(resident) != 0:
            raise Stop("in_use")
        return
    # Before anything is installed or restarted: an instance that no other member could reach is refused.
    async with gpu_resident._resident_connection(resident) as conn:
        address = await _address(conn, node, resident, work)
    await checkpoint()
    rc = await gpu_shared_volume_guest.prepare(resident, node, replace_kernel=node.allow_restart)
    if rc == 0:
        changed = not node.enrolled or node.address != address
        await _save(
            Node, node, now, "ready", status="ready", enrolled=True, address=address, changes=node.changes + changed
        )
    elif rc in {76, 78} or (rc == 80 and node.step == "restart_wait"):
        limit = RESTART_TIMEOUT if node.step == "restart_wait" else PREPARE_TIMEOUT
        if _age(node, now) >= limit:
            raise Stop("restart_failed" if node.step == "restart_wait" else "timeout")
        await _save(Node, node, now)
    elif rc == 80:
        await _save(Node, node, now, "restart")
    else:
        raise Stop(PREPARE_ERRORS.get(rc, "prepare_failed"))


def _attached(node, work):
    """Whether this instance may have a volume, which fixes its address in the lists of all members."""
    return any(row.resident_id == node.resident_id and row.step not in NOT_ATTACHED for row in work.members)


async def _address(conn, node, resident, work):
    """The verified address of an instance, or a Stop with the reason why it cannot be a member."""
    nodes = [row for row in work.project_nodes(node.project_id) if not row.retired and row.id != node.id]
    peers = [
        (other.instance_id, row.address, row.number < node.number)
        for row in sorted(nodes, key=lambda row: row.number)
        if row.enrolled and (other := work.residents.get(row.resident_id)) and other.instance_id
    ]
    try:
        address = await run_native(
            gpu_shared_volume_network.member_address,
            conn,
            resident.project_id,
            resident.instance_id,
            peers,
            node.address,
            [resident.fixed_ip, resident.floating_ip],
            resident.floating_ip,
        )
    except gpu_shared_volume_network.Refused as exc:
        raise Stop(str(exc)) from exc
    if any(row.address == address for row in nodes):
        # Neutron gave the address of a removed instance away. The kernel knows an address only once, and the old
        # member keeps it until nobody can need its journal any more.
        raise Stop("address_in_use")
    return address


async def _keep(node, resident, work, now):
    """Bring the address, the network rules and the members' list of one prepared instance up to date."""
    nodes = work.project_nodes(node.project_id)
    generation, table = gpu_shared_volume_guest.table(nodes)
    async with gpu_resident._resident_connection(resident) as conn:
        try:
            address = await _address(conn, node, resident, work)
        except Stop as exc:
            if str(exc) == "address_unknown" or _attached(node, work):
                raise
            # It holds nothing, so it leaves the lists and does not keep its address from others.
            await _save(
                Node,
                node,
                now,
                node.step,
                status="error",
                error=PREFIX + str(exc),
                enrolled=False,
                address="",
                changes=node.changes + 1,
            )
            return
        if address != node.address:
            # Until 1.58.17 the list held the floating IP, while the kernel of that instance already had the fixed
            # one for itself. Correcting that row never changes the entry of a mounted member; the guest checks it.
            if _attached(node, work) and node.address != resident.floating_ip:
                raise Stop("address_pending")
            await _save(Node, node, now, address=address, changes=node.changes + 1)
            return
        # One group for the project: every instance sets the same rules, for all members including itself.
        addresses = {row.address for row in nodes if row.enrolled and not row.retired}
        await run_native(
            gpu_shared_volume_network.reconcile, conn, resident.instance_id, resident.project_id, addresses
        )
    if node.status == "ready" and node.table_ack >= generation:
        await _save(Node, node, now)
        return
    await checkpoint()
    rc = await gpu_shared_volume_guest.apply_nodes(resident, node, table)
    if rc == 0 and node.status == "error":
        await _save(Node, node, now, "ready", status="ready", table_ack=generation)
    elif rc == 0:
        await _save(Node, node, now, table_ack=generation)
    elif rc in {76, 78}:
        await _save(Node, node, now)
    else:
        # The module is gone, somebody else runs a cluster here, or a volume mounted with an older list keeps the new
        # one out. Members that wait for this list stay unmounted.
        raise Stop(NODE_ERRORS.get(rc, "not_prepared"))


def _node_due(node, work, now):
    if not node.enrolled:
        return False
    if any(row.resident_id == node.resident_id and row.step == "wait" for row in work.members):
        return True
    idle = base._db_time(now) - node.updated_at
    if node.status == "error":
        return idle >= RETRY_EVERY
    generation, _ = gpu_shared_volume_guest.table(work.project_nodes(node.project_id))
    return node.table_ack < generation or idle >= CHECK_EVERY


async def _node(node, work, now):
    resident = work.residents.get(node.resident_id)
    try:
        if resident is None or resident.status in gpu_resident_capabilities.LEAVING:
            if node.step != "retiring":
                await _save(Node, node, now, "retiring")
            elif _age(node, now) >= RETIRE_AFTER:
                await _save(Node, node, now, "retired", status="ready", retired=True, changes=node.changes + 1)
            return
        if resident.status != "ready" or not resident.floating_ip:
            if node.status == "working" and _age(node, now) >= PREPARE_TIMEOUT:
                raise Stop("resident_unavailable")
            return
        if node.status == "working":
            await _prepare(node, resident, work, now)
        elif _node_due(node, work, now):
            await _keep(node, resident, work, now)
    except DispatcherUnavailable:
        raise
    except Stop as exc:
        await _save(Node, node, now, node.step, status="error", error=PREFIX + str(exc))
    except gpu_resident_ssh.ManagementSshError:
        if node.status == "working" and _age(node, now) >= PREPARE_TIMEOUT:
            await _save(Node, node, now, node.step, status="error", error=PREFIX + "resident_unavailable")
    except Exception as exc:
        LOG.warning("Shared volume instance failed (id=%s, step=%s, type=%s)", node.id, node.step, type(exc).__name__)
        if node.status == "working" and _age(node, now) >= PREPARE_TIMEOUT:
            await _save(Node, node, now, node.step, status="error", error=PREFIX + "timeout")


# ---------------------------------------------------------------------------
# Volumes
# ---------------------------------------------------------------------------


async def _volume(row, work, now):
    resident = next(
        (
            item
            for item in work.residents.values()
            if item.project_id == row.project_id and item.trust_id and item.status == "ready"
        ),
        None,
    )
    try:
        if resident is None:
            raise Stop("resident_unavailable")
        async with gpu_resident._resident_connection(resident) as conn:
            await _advance_volume(conn, row, now)
    except DispatcherUnavailable:
        raise
    except Stop as exc:
        await _save(Volume, row, now, row.step, status="error", error=PREFIX + str(exc))
    except Exception as exc:
        LOG.warning("Shared volume step failed (id=%s, step=%s, type=%s)", row.id, row.step, type(exc).__name__)
        if _age(row, now) >= TIMEOUT:
            await _save(Volume, row, now, row.step, status="error", error=PREFIX + "timeout")
        else:
            await _save(Volume, row, now)


async def _call(row, now, pending, call, *args, **kwargs):
    if not await _save(Volume, row, now, pending):
        return
    try:
        await run_native(call, *args, **kwargs)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        if _definite(exc):
            raise Stop("quota" if exc.status_code == 413 else "native_rejected") from exc
        # Unknown result: the pending step only observes and never repeats a create.


async def _advance_volume(conn, row, now):
    removing = row.step in {"delete", "delete_pending"}
    volume = await run_native(_lookup, conn, row)
    if volume is None:
        if row.step == "create":
            await _call(
                row,
                now,
                "create_pending",
                conn.block_storage.create_volume,
                name=_name(row),
                size=row.size_gb,
                volume_type=get_settings().gpu_resident_shared_volume_type,
                metadata={TAG: row.id},
            )
        elif removing and (row.volume_id or _age(row, now) >= SETTLE):
            await _save(Volume, row, now, delete=True)
        elif _age(row, now) >= SETTLE:
            raise Stop("create_unconfirmed")
        else:
            await _save(Volume, row, now)
        return
    if row.step in {"create", "create_pending"}:
        if volume.is_multiattach is not True:
            raise Stop("type")
        if volume.status == "available" and volume.attachments == []:
            await _save(Volume, row, now, "ready", status="ready", volume_id=volume.id)
        elif volume.status == "error" or _age(row, now) >= TIMEOUT:
            raise Stop("native_failed")
        else:
            await _save(Volume, row, now)
    elif removing:
        if volume.attachments != [] or volume.status == "in-use":
            raise Stop("outside_attachment")
        if row.step == "delete" and volume.status in {"available", "error", "error_deleting"}:
            await _call(row, now, "delete_pending", conn.block_storage.delete_volume, volume.id, ignore_missing=True)
        elif volume.status == "error_deleting" or _age(row, now) >= TIMEOUT:
            raise Stop("native_failed")
        else:
            await _save(Volume, row, now)
    else:
        raise Stop("identity")


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------


async def _observe(conn, volume, resident, servers):
    """(attached | absent | transition, whether something else than a member is attached)."""
    try:
        found = await run_native(nova.list_volume_attachments, conn, resident.instance_id)
    except ResourceNotFound:
        found = []
    matches = [item for item in found if (item.get("volume_id") or item.get("id")) == volume.id]
    if len(matches) > 1 or any(item.get("delete_on_termination") is True for item in matches):
        raise Stop("identity")
    if not isinstance(volume.attachments, list):
        raise Stop("identity")
    mine = [item for item in volume.attachments if item.get("server_id") == resident.instance_id]
    outside = shared.outside_attachments(volume, servers)
    if mine and matches and volume.status == "in-use":
        return "attached", outside
    if not mine and not matches and volume.status in {"available", "in-use"}:
        return "absent", outside
    return "transition", outside


async def _fail(member, now, code):
    """Give the volume back; the row stays afterwards to tell the user why."""
    if member.step == "wait":
        return await _save(Member, member, now, LEFT, status="error", error=PREFIX + code)
    step = "unmount" if member.step in MAY_BE_MOUNTED or member.step == "format" else "detach"
    await _save(Member, member, now, step, error=PREFIX + code, leaving=True)


async def _finish(member, now):
    if member.last_error_code:
        await _save(Member, member, now, LEFT, status="error", error=member.last_error_code)
    else:
        await _save(Member, member, now, delete=True)


def _assert_peers_current(member, work):
    """A member that has the volume mounted with an older list refuses everybody until it lets the volume go once."""
    for peer in work.others(member):
        node = work.node(peer.resident_id)
        if peer.step in MAY_BE_MOUNTED and node is not None and node.last_error_code == PREFIX + "address_pending":
            raise Stop("peer_address_pending")


async def _peers_know(member, work, generation):
    """Mounting next to a member whose list lacks this instance would destroy the file system."""
    for peer in work.others(member):
        if peer.step not in MAY_BE_MOUNTED:
            continue
        other = work.node(peer.resident_id)
        if other is not None and other.table_ack >= generation:
            continue
        resident = work.residents.get(peer.resident_id)
        if resident is None:
            return False
        try:
            async with gpu_resident._resident_connection(resident) as conn:
                server = await run_native(nova.get_server, conn, resident.instance_id)
        except ResourceNotFound:
            continue
        # A server that is off has nothing mounted, and mounts later only with the list of that moment.
        if str(server.status).upper() != "SHUTOFF":
            return False
    return True


async def _guest(resident, node, table, member, volume, action, **kwargs):
    await checkpoint()
    return await gpu_shared_volume_guest.run(resident, node, table, member, volume, action, **kwargs)


async def _mounting(member, volume, node, resident, work, now):
    generation, table = gpu_shared_volume_guest.table(work.project_nodes(node.project_id))
    if member.step == "format":
        if work.others(member) or volume.formatted:
            raise Stop("identity")
        rc = await _guest(resident, node, table, member, volume, "format")
        if rc == 0:
            # Recorded before anybody else can join; a repeated step finds the file system and formats nothing.
            if await _save(Volume, volume, now, "ready", status="ready", formatted=True):
                await _save(Member, member, now, "mount")
        elif rc in {76, 78}:
            await _patient(member, now, "format_failed")
        else:
            await _unprepared(node, now, rc)
            await _fail(member, now, "not_empty" if rc == 79 else NODE_ERRORS.get(rc, "format_failed"))
        return
    _assert_peers_current(member, work)
    if node.table_ack < generation or not await _peers_know(member, work, generation):
        waited = _age(member, now) >= SETTLE
        if waited and node.status == "error":
            raise Stop(_reason(node))
        await _save(Member, member, now, error=PREFIX + "peer_unreachable" if waited else None)
        return
    rc = await _guest(resident, node, table, member, volume, "mount")
    if rc in {0, 74}:
        note = PREFIX + "home_blocked" if rc else None
        await _save(Member, member, now, "mounted", status="ready", error=note)
    elif rc in {76, 78}:
        await _patient(member, now, "mount_failed")
    elif rc in {91, 94} and base._db_time(now) - member.created_at < JOIN_PATIENCE:
        # The new revision mounts again. The reason is visible meanwhile.
        await _save(Member, member, now, "mount", error=PREFIX + MOUNT_ERRORS[rc])
    else:
        await _unprepared(node, now, rc)
        await _fail(member, now, MOUNT_ERRORS.get(rc, "mount_failed"))


async def _unprepared(node, now, rc):
    """The module or the tools are gone, for example after another kernel was installed, or the address is not the
    expected one. Show that on the instance."""
    if rc in NODE_ERRORS:
        await _save(Node, node, now, "ready", status="error", error=PREFIX + NODE_ERRORS[rc], table_ack=0)


async def _patient(member, now, code):
    if _age(member, now) >= TIMEOUT:
        await _fail(member, now, code)
    else:
        await _save(Member, member, now)


async def _mounted(member, volume, node, resident, state, outside, table, now):
    if state == "absent":
        return await _fail(member, now, "detached_outside")
    rc = await _guest(
        resident, node, table, member, volume, "status", check=f"c{int(now.timestamp() // CHECK_EVERY.total_seconds())}"
    )
    if rc == 70:
        # The instance restarted. Nothing in the guest mounts by itself, because only we have the current list.
        await _save(Member, member, now, "mount")
    elif rc != 78:
        note = PREFIX + "outside_attachment" if outside else member.last_error_code
        await _save(Member, member, now, error=note)


def _reason(node):
    return (node.last_error_code or PREFIX + "not_prepared").removeprefix(PREFIX)


async def _start(member, node, resident, work, now):
    """Every reason that is known before the volume is attached ends the request here."""
    if node.status == "error":
        raise Stop(_reason(node))
    if not node.enrolled:
        raise Stop("not_prepared")
    if node.status != "ready":
        return
    _assert_peers_current(member, work)
    generation, _ = gpu_shared_volume_guest.table(work.project_nodes(node.project_id))
    peers = [work.node(row.resident_id) for row in work.others(member) if row.step in MAY_BE_MOUNTED]
    if any(row is None or row.table_ack < generation for row in [node, *peers]) and _age(member, now) < SETTLE:
        return  # The answers may refuse the new list. After that, the mount waits for them.
    async with gpu_resident._resident_connection(resident) as conn:
        address = await _address(conn, node, resident, work)
    if address == node.address:
        await _save(Member, member, now, "attach")
    # Otherwise the instance gets its new address first; a waiting member does not keep it from that.


async def _advance_member(member, volume, node, resident, work, now, leaving):
    if member.step == "wait" and (leaving or volume.status == "error"):
        if not leaving:
            await _save(Member, member, now, LEFT, status="error", error=volume.last_error_code)
        else:
            await _save(Member, member, now, delete=True)
        return
    if member.step == "wait":
        if volume.status == "ready" and volume.volume_id and node is not None:
            await _start(member, node, resident, work, now)
        return
    servers = {
        work.residents[row.resident_id].instance_id
        for row in [member, *work.others(member)]
        if row.resident_id in work.residents
    }
    async with gpu_resident._resident_connection(resident) as conn:
        native = await run_native(_lookup, conn, volume)
        if native is None:
            raise Stop("volume_missing")
        try:
            server = await run_native(nova.get_server, conn, resident.instance_id)
            if not gpu_resident._server_matches(resident, server):
                raise Stop("identity")
            power = str(server.status).upper()
        except ResourceNotFound:
            power = "GONE"
        if native.is_multiattach is not True and not leaving:
            raise Stop("type")
        state, outside = await _observe(conn, native, resident, servers)
        if member.step in {"attach", "attach_pending"}:
            if state == "attached":
                if leaving:
                    await _save(Member, member, now, "detach")
                elif outside:
                    await _fail(member, now, "outside_attachment")
                else:
                    await _save(Member, member, now, "mount" if volume.formatted else "format")
            elif state == "absent" and leaving and (member.step == "attach" or _age(member, now) >= SETTLE):
                await _finish(member, now)
            elif state == "absent" and member.step == "attach":
                if outside:
                    await _save(Member, member, now, LEFT, status="error", error=PREFIX + "outside_attachment")
                elif await _save(Member, member, now, "attach_pending"):
                    await _native(member, now, nova.attach_volume, conn, resident.instance_id, native.id)
            elif state == "absent" and base._db_time(now) - member.created_at >= TIMEOUT:
                await _save(Member, member, now, LEFT, status="error", error=PREFIX + "attach_failed")
            elif state == "absent" and _age(member, now) >= SETTLE:
                await _save(Member, member, now, "attach")  # Nova refuses a second attachment to the same server.
            else:
                await _patient(member, now, "attach_failed")
        elif member.step in {"format", "mount"} and not leaving:
            if state != "attached" or outside or power != "ACTIVE":
                await _fail(member, now, "outside_attachment" if outside else "mount_failed")
            else:
                await _mounting(member, volume, node, resident, work, now)
        elif member.step == "mounted" and not leaving:
            _, table = gpu_shared_volume_guest.table(work.project_nodes(node.project_id))
            if power == "ACTIVE":
                await _mounted(member, volume, node, resident, state, outside, table, now)
        elif member.step in {"format", "mount", "mounted", "unmount"}:
            if member.step != "unmount":
                await _save(Member, member, now, "unmount", leaving=True)
            elif power in {"SHUTOFF", "GONE"}:
                await _save(Member, member, now, "detach", error=member.last_error_code)
            else:
                await _unmount(member, volume, node, resident, work, now)
        elif state == "absent":
            await _finish(member, now)
        elif state == "attached" and (member.step == "detach" or _age(member, now) >= SETTLE):
            if await _save(Member, member, now, "detach_pending", error=member.last_error_code):
                await _native(member, now, nova.detach_volume, conn, resident.instance_id, native.id)
        else:
            await _save(Member, member, now)


async def _native(member, now, call, *args):
    try:
        await run_native(call, *args)
    except DispatcherUnavailable:
        raise
    except Exception as exc:
        if _definite(exc) and member.step == "attach_pending":
            await _fail(member, now, "attach_failed")
        # Otherwise the next observation decides; a member is never lost by a wrong guess.
        LOG.warning(
            "Shared volume call failed (member=%s, step=%s, type=%s)", member.id, member.step, type(exc).__name__
        )


async def _unmount(member, volume, node, resident, work, now):
    _, table = gpu_shared_volume_guest.table(work.project_nodes(node.project_id))
    rc = await _guest(resident, node, table, member, volume, "unmount")
    if rc == 0:
        kept = member.last_error_code
        resolved = kept and kept.endswith(("_busy", "_unmount_blocked"))
        await _save(Member, member, now, "detach", error=None if resolved else kept)
    elif rc == 78:
        # After another member died, the kernel lets nobody unmount until its journal is recovered: up to 30 minutes.
        await _save(Member, member, now)
    else:
        # The new revision runs the unmount again. Never forced: an open file keeps the member where it is.
        await _save(Member, member, now, "unmount", error=PREFIX + ("busy" if rc == 75 else "unmount_blocked"))


async def _member(member, work, now):
    volume, resident = work.volumes.get(member.shared_id), work.residents.get(member.resident_id)
    node = work.node(member.resident_id)
    leaving = member.leaving or (member.resident_id, volume.user_id) not in work.bookings
    if resident is None or (resident.status != "ready" and not (leaving and resident.instance_id)):
        return
    try:
        if not leaving and not await space_policy.allows_deferred_work(resident.domain_id):
            return
        await _advance_member(member, volume, node, resident, work, now, leaving)
    except DispatcherUnavailable:
        raise
    except Stop as exc:
        if leaving:
            await _save(Member, member, now, error=PREFIX + str(exc))
        else:
            await _fail(member, now, str(exc))
    except Exception as exc:
        LOG.warning("Shared volume member failed (id=%s, step=%s, type=%s)", member.id, member.step, type(exc).__name__)
        await _save(Member, member, now)


def _due(member, work, now):
    volume = work.volumes.get(member.shared_id)
    if volume is None or member.step == LEFT or member.resident_id in work.changing:
        return False
    use = (member.resident_id, volume.user_id)
    leaving = member.leaving or use not in work.bookings
    if member.step in {"mounted", "unmount"} and not member.leaving and use in work.closing:
        # Withdrawing the account first ends the user's programs, which closes their files.
        return False
    idle = base._db_time(now) - member.updated_at
    if member.step == "mounted" and not leaving:
        return idle >= CHECK_EVERY
    if member.step == "unmount" and member.last_error_code and member.last_error_code.endswith(("busy", "blocked")):
        return idle >= RETRY_EVERY
    return True


async def _read(now) -> Work | None:
    at = base._db_time(now)
    async with base._storage() as session:
        nodes = list(await session.scalars(select(Node).where(Node.retired.is_(False))))
        volumes = {row.id: row for row in await session.scalars(select(Volume))}
        if not nodes and not volumes:
            return None
        members = list(await session.scalars(select(Member).order_by(Member.updated_at, Member.id)))
        # The generation counts every change ever made, so the retired rows belong to the sum.
        nodes += list(await session.scalars(select(Node).where(Node.retired.is_(True))))
        projects = {row.project_id for row in [*nodes, *volumes.values()]}
        residents = {
            row.resident_id: row
            for row in await session.scalars(
                select(GpuResidentInstance).where(
                    or_(
                        GpuResidentInstance.project_id.in_(projects),
                        GpuResidentInstance.resident_id.in_([row.resident_id for row in nodes]),
                    )
                )
            )
        }
        used = select(GpuReservation.resident_id, GpuReservation.user_id).where(
            GpuReservation.resident_id.in_([row.resident_id for row in members]),
            GpuReservation.mode == "resident",
            GpuReservation.starts_at <= at,
        )
        current = and_(GpuReservation.status == "active", GpuReservation.ends_at > at)
        # Ended, but the account is not withdrawn yet. That only delays an unmount for a while, because an
        # ordinary unmount is safe without it too. While login goes on after a booking, data can still be copied.
        closing = select(GpuReservation).where(
            GpuReservation.resident_id.in_([row.resident_id for row in members]),
            GpuReservation.mode == "resident",
            GpuReservation.starts_at <= at,
            ~current,
            GpuReservation.instance_id.is_not(None),
            GpuReservation.resource_released_at.is_(None),
            GpuReservation.ends_at > base._db_time(now - SETTLE - timedelta(minutes=120)),
        )
        changing = select(Node.resident_id).where(gpu_resident_packages.changing(Node.resident_id))
        return Work(
            nodes,
            residents,
            volumes,
            members,
            bookings={tuple(row) for row in await session.execute(used.where(current))},
            closing={
                (row.resident_id, row.user_id)
                for row in await session.scalars(closing)
                if access_window.withdraw_until(row) > base._db_time(now - SETTLE)
            },
            changing=set(await session.scalars(changing)),
        )


async def tick(*, now=None) -> int:
    """Also runs with the feature switched off, so that existing members can always leave."""
    now = base._clock(now)
    work = await _read(now)
    if work is None:
        return 0
    # Package work and volume steps on one instance take turns, like the other volumes.
    jobs = [(_node, node) for node in work.nodes if not node.retired and node.resident_id not in work.changing]
    jobs += [(_volume, row) for row in work.volumes.values() if row.status == "working"]
    jobs += [(_member, row) for row in work.members if _due(row, work, now)]
    for offset in range(0, len(jobs), 4):
        results = await asyncio.gather(
            *(run(row, work, now) for run, row in jobs[offset : offset + 4]), return_exceptions=True
        )
        for result in results:
            if isinstance(result, (DispatcherUnavailable, asyncio.CancelledError)):
                raise result
            if isinstance(result, BaseException):
                LOG.warning("Could not checkpoint shared volume step (type=%s)", type(result).__name__)
    return len(jobs)
