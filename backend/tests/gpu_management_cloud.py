"""Nova, Neutron and Cinder as far as creating and reaching a private-only resident depends on them.

Every provider rule that broke this feature in production is modelled: Nova uses the default group when none is given,
a floating IP needs a router whose gateway is on its network, a group in use cannot be deleted, and a connection only
arrives when some group of the port admits it from where it comes.
"""

import copy
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network
from types import SimpleNamespace
from uuid import uuid4

from openstack.block_storage.v3.volume import Volume
from openstack.compute.v2.server import Server
from openstack.exceptions import ConflictException, ResourceNotFound
from openstack.network.v2.floating_ip import FloatingIP
from openstack.network.v2.network import Network
from openstack.network.v2.security_group import SecurityGroup

PROJECT = "project-1"
LAB, PUBLIC, TENANT, SUBNET = "net-lab", "net-public", "net-tenant", "subnet-tenant"
SUBNET_CIDR = "192.168.0.0/24"
CONTROLLER, GATEWAY, LAB_USER = "172.30.0.11", "192.168.0.9", "172.30.9.9"


class Crash(BaseException):
    """The process dies; nothing after this point runs."""


class Cloud:
    """``crash_at`` is the index of the provider write that kills the process, before or after it takes effect."""

    def __init__(self):
        self.compute = self.network = self.block_storage = self
        self._afterglow_project_id = PROJECT
        self.events, self.crash_at, self.crash_before, self.lose_reply = [], None, False, None
        self.live, self.port_rows, self.floating, self.groups, self.disks = {}, {}, {}, {}, {}
        # The public network comes first, so "the first external network" is the wrong one.
        self.network_rows = [
            Network.new(id=network_id, name=name, status="ACTIVE", is_router_external=external)
            for network_id, name, external in (
                (PUBLIC, "public", True),
                (LAB, "lab", True),
                (TENANT, "default", False),
            )
        ]
        self.router_gateway = LAB
        self.clock = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
        self.counter = 0
        self.slow_delete = False
        self.labels, self.goes_with_server = {}, set()  # Disks that Nova deletes together with their server.
        self.add_group("default", ingress=[self.rule(remote_group_id="self")])
        self.events.clear()

    def write(self, name, change):
        index = len(self.events)
        self.events.append(name)
        if self.crash_at == index and self.crash_before:
            raise Crash
        result = change()
        if self.crash_at == index:
            raise Crash
        if self.lose_reply == name:
            self.lose_reply = None
            raise TimeoutError(name)
        return result

    def stamp(self, seconds=1):
        self.clock += timedelta(seconds=seconds)
        return self.clock.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Security groups

    def rule(self, *, low=None, high=None, protocol=None, **source):
        self.counter += 1
        return {
            "id": f"rule-{self.counter}",
            "direction": "ingress",
            "ethertype": "IPv4",
            "protocol": protocol,
            "port_range_min": low,
            "port_range_max": high if high is not None else low,
            "remote_ip_prefix": None,
            "remote_group_id": None,
            **source,
        }

    def add_group(self, name, *, ingress=(), project=PROJECT, description=""):
        self.counter += 1
        outgoing = {**self.rule(), "direction": "egress"}
        group = SecurityGroup.new(
            id=f"group-{self.counter:03}",
            name=name,
            description=description,
            project_id=project,
            security_group_rules=[outgoing, *ingress],
        )
        self.groups[group.id] = group
        return group

    def security_groups(self, *, project_id=None, name=None):
        return [
            copy.deepcopy(group)
            for group in self.groups.values()
            if project_id in (None, group.project_id) and name in (None, group.name)
        ]

    def get_security_group(self, group_id):
        if group_id not in self.groups:
            raise ResourceNotFound
        return self.groups[group_id]

    def create_security_group(self, *, name, description, project_id=None):
        return self.write("group:create", lambda: self.add_group(name, description=description))

    def delete_security_group(self, group_id, *, ignore_missing):
        def change():
            if any(group_id in port.security_group_ids for port in self.port_rows.values()):
                raise ConflictException("in use", http_status=409)
            self.groups.pop(group_id, None)

        self.write("group:delete", change)

    def create_security_group_rule(self, *, security_group_id, direction, ether_type, project_id=None, **values):
        def change():
            rule = self.rule(
                low=values.get("port_range_min"),
                high=values.get("port_range_max"),
                protocol=values.get("protocol"),
                remote_ip_prefix=values.get("remote_ip_prefix"),
            )
            self.groups[security_group_id].security_group_rules.append({**rule, "direction": direction})
            return SimpleNamespace(**values, id=rule["id"], direction=direction, ether_type=ether_type)

        return self.write("rule:create", change)

    def delete_security_group_rule(self, rule_id, *, ignore_missing):
        def change():
            for group in self.groups.values():
                group.security_group_rules = [item for item in group.security_group_rules if item["id"] != rule_id]

        self.write("rule:delete", change)

    # Networks, ports and floating IPs

    def networks(self, **_):
        return list(self.network_rows)

    def get_network(self, network_id):
        found = next((item for item in self.network_rows if item.id == network_id), None)
        if found is None:
            raise ResourceNotFound
        return found

    def subnets(self, *, network_id=None):
        rows = [SimpleNamespace(id=SUBNET, network_id=TENANT, cidr=SUBNET_CIDR, ip_version=4)]
        return [row for row in rows if network_id in (None, row.network_id)]

    def get_subnet(self, subnet_id):
        return next(row for row in self.subnets() if row.id == subnet_id)

    def routers(self):
        return [SimpleNamespace(id="router-1", external_gateway_info={"network_id": self.router_gateway})]

    def ports(self, *, device_id=None, device_owner=None, network_id=None, **_):
        if device_owner is not None:
            router = SimpleNamespace(
                id="port-router", device_id="router-1", network_id=TENANT, fixed_ips=[{"subnet_id": SUBNET}]
            )
            return [router] if device_owner == "network:router_interface" else []
        return [port for port in self.port_rows.values() if port.device_id == device_id]

    def get_port(self, port_id):
        return self.port_rows[port_id]

    def update_port(self, port_id, **values):
        def change():
            port = self.port_rows[port_id]
            for key, value in values.items():
                setattr(port, "security_group_ids" if key == "security_groups" else key, value)
            return port

        return self.write("port:update", change)

    def ips(self, *, port_id=None, project_id=None, description=None):
        return [
            copy.deepcopy(item)
            for item in self.floating.values()
            if port_id in (None, item.port_id)
            and project_id in (None, item.project_id)
            and description in (None, item.description)
        ]

    def get_ip(self, floating_id):
        return self.floating[floating_id]

    def _attach(self, floating, port_id, fixed):
        port = self.port_rows[port_id]
        fixed = fixed or port.fixed_ips[0]["ip_address"]
        if self.router_gateway != floating.floating_network_id:
            raise ResourceNotFound("no router")
        if any(
            (item.port_id, item.fixed_ip_address, item.floating_network_id)
            == (port_id, fixed, floating.floating_network_id)
            for item in self.floating.values()
            if item.id != floating.id
        ):
            raise ConflictException("already has a floating IP", http_status=409)
        floating.port_id, floating.fixed_ip_address = port_id, fixed

    def add_floating(self, network_id, *, port_id=None, fixed=None, description="", after=1):
        self.counter += 1
        prefix = "172.30.200" if network_id == LAB else "117.16.137"
        item = FloatingIP.new(
            id=f"fip-{self.counter:03}",
            floating_ip_address=f"{prefix}.{self.counter}",
            floating_network_id=network_id,
            description=description,
            project_id=PROJECT,
            port_id=None,
            fixed_ip_address=None,
            created_at=self.stamp(after),
        )
        if port_id is not None:
            self._attach(item, port_id, fixed)
        self.floating[item.id] = item
        return item

    def create_ip(self, *, floating_network_id, port_id=None, fixed_ip_address=None, description=""):
        return self.write(
            "fip:create",
            lambda: self.add_floating(
                floating_network_id, port_id=port_id, fixed=fixed_ip_address, description=description
            ),
        )

    def update_ip(self, floating_id, **values):
        def change():
            item = self.floating[getattr(floating_id, "id", floating_id)]
            if "port_id" in values:
                self._attach(item, values["port_id"], values.get("fixed_ip_address"))
            if "description" in values:
                item.description = values["description"]
            return item

        return self.write("fip:update", change)

    def delete_ip(self, floating_id, *, ignore_missing):
        self.write("fip:delete", lambda: self.floating.pop(floating_id, None))

    # Cinder

    def create_volume(self, **values):
        volume = Volume.new(id=str(uuid4()), status="available", project_id=PROJECT, attachments=[], **values)
        volume.is_multiattach, volume.is_bootable = False, bool(values.get("image_id") or values.get("imageRef"))
        self.disks[volume.id] = volume
        return volume

    def get_volume(self, volume_id):
        if volume_id not in self.disks:
            raise ResourceNotFound
        return self.disks[volume_id]

    def set_volume_metadata(self, volume_id, **labels):
        self.write("volume:label", lambda: self.labels.setdefault(volume_id, {}).update(labels))

    def wait_for_status(self, volume, **_):
        return volume

    def update_volume(self, volume_id, *, name, description=None):
        self.disks[volume_id].name = name

    def snapshots(self, **_):
        return []

    backups = snapshots

    def delete_volume(self, volume_id, *, ignore_missing):
        self.disks.pop(volume_id, None)

    # Nova

    def servers(self, **_):
        return list(self.live.values())

    def get_server(self, server_id):
        if server_id not in self.live:
            raise ResourceNotFound
        return self.live[server_id]

    def create_server(self, **body):
        def change():
            server_id = str(uuid4())
            names = [item["name"] for item in body.get("security_groups") or [{"name": "default"}]]
            groups = []
            for name in names:
                found = [group.id for group in self.groups.values() if name in (group.id, group.name)]
                assert len(found) == 1, f"Nova refuses an unknown or ambiguous group: {name}"
                groups += found
            number = len(self.port_rows) + 20
            port = SimpleNamespace(
                id=str(uuid4()),
                project_id=PROJECT,
                network_id=body["networks"][0]["uuid"],
                mac_address=f"fa:16:3e:00:00:{number:02}",
                device_id=server_id,
                device_owner="compute:nova",
                trunk_details=None,
                binding_vnic_type="normal",
                fixed_ips=[{"subnet_id": SUBNET, "ip_address": f"192.168.0.{number}"}],
                security_group_ids=groups,
                is_port_security_enabled=True,
                created_at=self.stamp(),
            )
            self.port_rows[port.id] = port
            for disk in body.get("block_device_mapping_v2") or []:
                self.disks[disk["uuid"]].attachments = [{"server_id": server_id}]
                if disk["delete_on_termination"]:
                    self.goes_with_server.add(disk["uuid"])
            created = self.stamp()
            self.live[server_id] = Server.new(
                id=server_id,
                name=body["name"],
                project_id=PROJECT,
                status="ACTIVE",
                metadata=dict(body["metadata"]),
                created_at=created,
                launched_at=self.stamp(40).rstrip("Z"),
                flavor={"id": body["flavorRef"]},
            )
            return self.live[server_id]

        return self.write("server:create", change)

    def get(self, path, *, microversion):
        server_id = path.split("/")[2]
        assert path == f"/servers/{server_id}/os-volume_attachments" and microversion == "2.79"
        rows = [
            {
                "serverId": server_id,
                "volumeId": disk.id,
                "device": "/dev/vda",
                "delete_on_termination": disk.id in self.goes_with_server,
            }
            for disk in self.disks.values()
            if disk.attachments == [{"server_id": server_id}]
        ]
        return SimpleNamespace(status_code=200, headers={}, json=lambda: {"volumeAttachments": rows})

    def wait_for_server(self, server, **_):
        return server

    def set_server_metadata(self, server_id, **values):
        self.write("server:label", lambda: self.live[server_id].metadata.update(values))

    def delete_server(self, server_id, *, force):
        def change():
            if not self.slow_delete:
                self.finish_delete(server_id)

        self.write("server:delete", change)

    def finish_delete(self, server_id):
        self.live.pop(server_id, None)
        for disk in [disk for disk in self.disks.values() if disk.attachments == [{"server_id": server_id}]]:
            disk.attachments = []
            if disk.id in self.goes_with_server:
                del self.disks[disk.id]
        for port in [port for port in self.port_rows.values() if port.device_id == server_id]:
            del self.port_rows[port.id]
            for item in self.floating.values():
                if item.port_id == port.id:
                    item.port_id = item.fixed_ip_address = None

    # What arrives at the guest

    def listens(self, address, source, port=22):
        """Whether a TCP connection from ``source`` reaches the guest behind ``address``."""
        for row in self.port_rows.values():
            fixed = row.fixed_ips[0]["ip_address"]
            floating = {item.floating_ip_address for item in self.floating.values() if item.port_id == row.id}
            local = ip_address(source) in ip_network(SUBNET_CIDR)
            # Nothing outside the tenant network has a route to a fixed address.
            if address not in floating and not (address == fixed and local):
                continue
            rules = [rule for key in row.security_group_ids for rule in self.groups[key].security_group_rules]
            return any(
                rule["direction"] == "ingress"
                and rule["protocol"] in (None, "tcp")
                and (rule["port_range_min"] is None or rule["port_range_min"] <= port <= rule["port_range_max"])
                and not rule["remote_group_id"]
                and ip_address(source) in ip_network(rule["remote_ip_prefix"] or "0.0.0.0/0")
                for rule in rules
            )
        return False

    def only_port(self):
        (port,) = self.port_rows.values()
        return port
