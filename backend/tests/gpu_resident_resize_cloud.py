"""Nova, Cinder and Neutron as far as a resident resize depends on them, including what Nova deletes by itself."""

from types import SimpleNamespace
from uuid import uuid4

from openstack.exceptions import BadRequestException, ConflictException, ResourceNotFound

from app.models.compute import FlavorInfo
from app.services import gpu_resident_resize_native as native
from app.services.flavor_eligibility import AFTERGLOW_FRONTEND_VISIBLE_SPEC

PROJECT = "vm-project"
MAC = "fa:16:3e:00:00:01"
RID, OLD, ROOT, DATA, PORT, FIP = (str(uuid4()) for _ in range(6))
GPU = {"pci_passthrough:alias": "h100:1,h100-audio:1"}


def flavor(name, vcpus, ram, *, disk=40, specs=GPU):
    return FlavorInfo(id=name, name=name, vcpus=vcpus, ram=ram, disk=disk, extra_specs=specs)


CURRENT, BIGGER, SMALLER = flavor("g.8", 8, 65536), flavor("g.16", 16, 131072), flavor("g.4", 4, 32768)


class Crash(BaseException):
    """The process dies; nothing after this point runs."""


class Cloud:
    """``crash_at`` is the index of the provider write that kills the process, before or after it takes effect."""

    def __init__(self):
        self.compute = self.block_storage = self.network = self
        self.roots = {ROOT}
        self._afterglow_project_id = PROJECT
        self.catalog = [
            CURRENT,
            BIGGER,
            SMALLER,
            flavor("g.same-size", 8, 65536),
            flavor("g.two-gpus", 16, 131072, specs={"pci_passthrough:alias": "h100:2,h100-audio:2"}),
            flavor("g.other-gpu", 16, 131072, specs={"pci_passthrough:alias": "a100:1,h100-audio:1"}),
            flavor("g.small-disk", 16, 131072, disk=20),
            flavor("g.hidden", 16, 131072, specs={**GPU, AFTERGLOW_FRONTEND_VISIBLE_SPEC: "false"}),
            flavor("cpu.16", 16, 131072, specs={}),
        ]
        self.local = {}
        self.events, self.crash_at, self.crash_before = [], None, False
        self.outcomes, self.created = {}, []
        self.lose_reply = False
        self.guest_prepared = self.unreachable = False
        self.guest_code = self.mount_code = 0
        self.disks = {
            vid: SimpleNamespace(
                id=vid,
                project_id=PROJECT,
                is_multiattach=False,
                status="in-use",
                size=size,
                is_bootable="true" if vid == ROOT else "false",
                volume_image_metadata={"image_id": "image-1"},
                attachments=[{"server_id": OLD, "volume_id": vid}],
            )
            for vid, size in ((ROOT, 100), (DATA, 500))
        }
        self.port = SimpleNamespace(
            id=PORT,
            project_id=PROJECT,
            network_id="network-1",
            mac_address=MAC,
            device_id=OLD,
            device_owner="compute:nova",
            trunk_details=None,
            binding_vnic_type="normal",
            fixed_ips=[{"subnet_id": "subnet-1", "ip_address": "10.0.0.5"}],
            security_group_ids=["group-1"],
            created_at="2026-01-01",
        )
        self.floating = [SimpleNamespace(id=FIP, floating_ip_address="203.0.113.7", fixed_ip_address="10.0.0.5")]
        self.live = {}
        self.add_server(OLD, "ACTIVE", CURRENT.id, {native.RESIDENT: RID, "note": "kept"})

    def add_server(self, sid, status, flavor_id, labels):
        self.live[sid] = SimpleNamespace(
            id=sid,
            project_id=PROJECT,
            name="lab-gpu",
            status=status,
            task_state=None,
            availability_zone="nova",
            key_name="key-1",
            image=None,
            image_id=None,
            metadata=labels,
            flavor_id=flavor_id,
            polls=0,
            keep=True,
            addresses={"net": [{"addr": "10.0.0.5"}, {"addr": "203.0.113.7"}]},
        )
        return self.live[sid]

    def write(self, name, change):
        index = len(self.events)
        self.events.append(name)
        if self.crash_at == index and self.crash_before:
            raise Crash
        result = change()
        if self.crash_at == index:
            raise Crash
        return result

    # Nova

    def get_server(self, sid):
        server = self.live.get(sid)
        if server is None:
            raise ResourceNotFound
        if server.status == "BUILD":
            server.polls += 1
            if server.polls > 1:
                server.status = self.outcomes.get(server.flavor_id, "ACTIVE")
        return server

    def servers(self, *, details):
        return list(self.live.values())

    def get(self, path, *, microversion):
        sid = path.split("/")[2]
        assert path == f"/servers/{sid}/os-volume_attachments" and microversion == "2.79"
        rows = [
            {
                "serverId": sid,
                "volumeId": vid,
                "device": "/dev/vda" if vid in self.roots else "/dev/vdb",
                "delete_on_termination": not self.live[sid].keep,
            }
            for vid, disk in self.disks.items()
            if any(item["server_id"] == sid for item in disk.attachments)
        ]
        return SimpleNamespace(status_code=200, headers={}, json=lambda: {"volumeAttachments": rows})

    def flavors(self):
        return [SimpleNamespace(id=item.id, ephemeral=self.local.get(item.id, 0), swap="") for item in self.catalog]

    def find_keypair(self, name, *, ignore_missing):
        return SimpleNamespace(name=name)

    def stop_server(self, sid):
        self.write("stop", lambda: setattr(self.live[sid], "status", "SHUTOFF"))

    def start_server(self, sid):
        assert self.port.device_id == sid, "a server must not start without its address"
        self.write("start", lambda: setattr(self.live[sid], "status", "ACTIVE"))

    def delete_server(self, sid, *, force):
        def change():
            server = self.live.pop(sid)
            if self.port and self.port.device_id == sid:
                self.port = None  # What Nova does to a port that it created.
            for vid, disk in list(self.disks.items()):
                if any(item["server_id"] == sid for item in disk.attachments):
                    if server.keep:
                        disk.attachments, disk.status = [], "available"
                    else:
                        del self.disks[vid]

        self.write(f"delete:{'old' if sid == OLD else 'new'}", change)

    def create_server(self, **body):
        def change():
            blocks = body["block_device_mapping_v2"]
            if self.outcomes.get(body["flavorRef"]) == "reject":
                raise BadRequestException("no", http_status=400)
            if self.port.device_id or any(self.disks[item["uuid"]].status != "available" for item in blocks):
                raise ConflictException("in use", http_status=409)
            assert not self.live, "two servers"
            assert all(item["delete_on_termination"] is False for item in blocks)
            assert [item["uuid"] for item in blocks if item["boot_index"] == 0] == [ROOT]
            assert body["networks"] == [{"port": PORT}] and body["name"] == "lab-gpu"
            assert body["metadata"]["note"] == "kept" and body["availability_zone"] == "nova"
            server = self.add_server(str(uuid4()), "BUILD", body["flavorRef"], body["metadata"])
            for item in blocks:
                disk = self.disks[item["uuid"]]
                disk.attachments, disk.status = [{"server_id": server.id, "volume_id": disk.id}], "in-use"
            self.port.device_id, self.port.device_owner = server.id, "compute:nova"
            self.created.append(server.flavor_id)
            return server

        server = self.write("create", change)
        if self.lose_reply:
            self.lose_reply = False
            raise TimeoutError
        return server

    # Cinder

    def get_volume(self, vid):
        if vid not in self.disks:
            raise ResourceNotFound
        return self.disks[vid]

    # Neutron

    def ports(self, *, device_id):
        return [self.port] if self.port and self.port.device_id == device_id else []

    def get_port(self, pid):
        if self.port is None or pid != PORT:
            raise ResourceNotFound
        return self.port

    def ips(self, *, port_id):
        return self.floating

    def update_port(self, pid, *, device_id, device_owner):
        def change():
            self.port.device_id, self.port.device_owner = device_id, device_owner

        self.write("port:" + ("bind" if device_id else "unbind"), change)

    def info(self, conn, sid):
        """``nova.get_server``: the flavor is the snapshot that Nova keeps in the server."""
        server = self.get_server(sid)
        used = {item.id: item for item in (CURRENT, BIGGER, SMALLER)}[server.flavor_id]
        snapshot = {"vcpus": used.vcpus, "ram": used.ram, "disk": used.disk, "extra_specs": used.extra_specs}
        return SimpleNamespace(id=sid, flavor_id="", flavor_name=used.name, _flavor_snapshot=snapshot)

    def assert_kept(self):
        """The disks, the address and its security group survived, and at most one server holds them."""
        assert set(self.disks) == {ROOT, DATA}
        assert (self.port.id, self.port.mac_address, self.port.security_group_ids) == (PORT, MAC, ["group-1"])
        assert self.floating[0].id == FIP
        assert len(self.live) <= 1
        for server in self.live.values():
            assert self.port.device_id == server.id
            assert all(disk.attachments[0]["server_id"] == server.id for disk in self.disks.values())
