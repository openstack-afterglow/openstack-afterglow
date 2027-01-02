"""The resize cloud plus Cinder snapshots, backups and labels, including what Cinder refuses."""

from types import SimpleNamespace
from uuid import uuid4

from openstack.exceptions import BadRequestException, ResourceNotFound

from tests.gpu_resident_resize_cloud import DATA, PROJECT, ROOT, Cloud, Crash

LABELS = "meta" + "data"


class DiskCloud(Cloud):
    def __init__(self):
        super().__init__()
        self.points, self.copies = {}, {}
        self.stuck = set()  # IDs that Cinder accepts for deletion and then keeps.
        self.calls = []
        self.created_points = []
        self.quota = {"snapshots": 100, "gigabytes": 50_000, "backups": 10, "backup_gigabytes": 50_000}
        self.kill, self.kill_before = set(), True  # Each named write kills the process once.
        setattr(self, "set_volume_" + LABELS, self.label)
        for vid, disk in self.disks.items():
            disk.name = "lab-gpu-boot-1234" if vid == ROOT else "data"

    def add_point(self, volume=ROOT, name="manual", *, labels=None, copy=False, status="available"):
        row = SimpleNamespace(
            id=str(uuid4()),
            name=name,
            status=status,
            volume_id=volume,
            size=self.disks[volume].size,
            project_id=PROJECT,
            user_id="alice",
            description="",
            created_at="2026-06-01T03:00:00+00:00",
            is_incremental=False,
            has_dependent_backups=False,
        )
        setattr(row, LABELS, labels or {})
        (self.copies if copy else self.points)[row.id] = row
        return row.id

    def write(self, name, change):
        kill = name in self.kill
        self.kill.discard(name)
        if kill and self.kill_before:
            raise Crash
        result = super().write(name, change)
        if kill:
            raise Crash
        return result

    # The filters are ignored on purpose: the callers must not depend on them.

    def snapshots(self, **filters):
        return list(self.points.values())

    def backups(self, **filters):
        return list(self.copies.values())

    def volumes(self, **filters):
        return list(self.disks.values())

    def delete_snapshot(self, sid, *, ignore_missing):
        self.calls.append(("snapshot", sid))
        self.write("delete:snapshot", lambda: sid in self.stuck or self.points.pop(sid, None))

    def delete_volume(self, vid, *, ignore_missing):
        def change():
            if any(row.volume_id == vid for row in self.points.values()):
                raise BadRequestException("has snapshots", http_status=400)
            disk = self.disks.get(vid)
            if disk is None:
                return
            if disk.attachments or disk.status not in {"available", "error"}:
                raise BadRequestException("busy", http_status=400)
            if vid not in self.stuck:
                del self.disks[vid]

        self.calls.append(("volume", vid))
        self.write("delete:volume", change)

    # Recovery points and limits

    def create_snapshot(self, *, volume_id, name, is_forced, description, **labels):
        assert is_forced and self.disks[volume_id].status in {"in-use", "available"}
        self.created_points.append(("snapshot", volume_id))
        return self.points[self.add_point(volume_id, name, labels=labels[LABELS], status="creating")]

    def create_backup(self, *, volume_id, name, is_incremental, force, description):
        assert force and self.disks[volume_id].status in {"in-use", "available"}
        self.created_points.append(("backup", volume_id))
        row = self.copies[self.add_point(volume_id, name, copy=True, status="creating")]
        row.is_incremental = is_incremental
        return row

    def get_snapshot(self, sid):
        return self._read(self.points, sid)

    def get_backup(self, bid):
        return self._read(self.copies, bid)

    def _read(self, rows, key):
        if key not in rows:
            raise ResourceNotFound
        return rows[key]

    def delete_backup(self, bid, *, ignore_missing=True):
        self.calls.append(("backup", bid))
        self.copies.pop(bid)

    def get_limits(self):
        def size(rows):
            return sum(row.size for row in rows.values())

        used = {
            "max_total_snapshots": self.quota["snapshots"],
            "max_total_volume_gigabytes": self.quota["gigabytes"],
            "max_total_backups": self.quota["backups"],
            "max_total_backup_gigabytes": self.quota["backup_gigabytes"],
            "total_snapshots_used": len(self.points),
            "total_gigabytes_used": size(self.disks) + size(self.points),
            "total_backups_used": len(self.copies),
            "total_backup_gigabytes_used": size(self.copies),
        }
        return SimpleNamespace(absolute=SimpleNamespace(**used))

    def update_volume(self, vid, *, name, description):
        self.write("rename", lambda: vars(self.disks[vid]).update(name=name, description=description))

    def label(self, vid, **labels):
        self.write("label", lambda: vars(self.disks[vid]).update(labels=labels))

    def assert_other_disks_kept(self):
        assert DATA in self.disks
        assert all(target != DATA for _, target in self.calls)
