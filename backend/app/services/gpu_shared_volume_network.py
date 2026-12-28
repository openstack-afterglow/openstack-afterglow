"""The Neutron side of the cluster connection: the address of every member, and one security group per project that
opens TCP 7777 between prepared instances only.

The members compare their lists of addresses, and the kernel accepts a connection only from an address in the list. So
there is one address per member that is true everywhere: the fixed address in a subnet that all members share. Traffic
inside a subnet passes no router, so nothing translates it. A floating IP is never such an address.
"""

from ipaddress import IPv4Address

from openstack.exceptions import ConflictException

NAME = "afterglow-gpu-shared-volumes"
DESCRIPTION = "Afterglow: shared volumes between prepared resident GPU instances"
PORT = 7777


class Refused(Exception):
    """A stable user-facing code."""


def _fixed(conn, project_id: str, server_id: str) -> dict[str, str]:
    """The fixed IPv4 addresses of a server with their subnets, as Neutron assigned them."""
    found = {}
    for port in conn.network.ports(device_id=server_id):
        if port.device_id != server_id or port.project_id not in (None, project_id):
            continue
        for item in port.fixed_ips or ():
            try:
                found[str(IPv4Address(item.get("ip_address")))] = item["subnet_id"]
            except ValueError:
                continue
    return found


def member_address(
    conn,
    project_id: str,
    server_id: str,
    peers: list[tuple[str, str, bool]],
    current: str,
    known: list[str | None],
    floating: str | None,
) -> str:
    """The address of a server in the subnet of the other members. ``peers`` are their servers and addresses, and
    whether they have a lower number; ``current`` is the recorded address, and ``known`` only breaks a tie between
    several addresses of this server. Nothing here comes from the guest."""
    own = _fixed(conn, project_id, server_id)
    # A new or moved instance follows the others. Of two that were prepared at once, the lower number keeps its network.
    others = [(peer, address) for peer, address, lower in peers if lower or current not in own]
    subnet = next((found for peer, address in others if (found := _fixed(conn, project_id, peer).get(address))), None)
    usable = [address for address, own_subnet in own.items() if subnet in (None, own_subnet)]
    if own and not usable:
        raise Refused("other_network")
    if len(usable) > 1 and not {current, *known} & set(usable) and floating:
        known = [item.fixed_ip_address for item in conn.network.ips(floating_ip_address=floating)]
    for address in (current, *known):
        if address in usable:
            return address
    if len(usable) != 1:
        raise Refused("address_unknown")
    return usable[0]


def reconcile(conn, server_id: str, project_id: str, addresses: set[str]) -> None:
    """Idempotent, and the same for every member: the group belongs to the project, so ``addresses`` must be all of them.
    A lost answer can leave a second group; the oldest identifier wins and both allow the same."""
    network = conn.network
    groups = sorted(
        (
            group
            for group in network.security_groups(name=NAME, project_id=project_id)
            if group.name == NAME and group.description == DESCRIPTION and group.project_id == project_id
        ),
        key=lambda group: group.id,
    )
    group = groups[0] if groups else network.create_security_group(name=NAME, description=DESCRIPTION)
    wanted = {f"{address}/32" for address in addresses}

    def missing(*, clean: bool) -> set[str]:
        left = set(wanted)
        for rule in list(network.security_group_rules(security_group_id=group.id, direction="ingress")):
            exact = (rule.protocol, rule.port_range_min, rule.port_range_max) == ("tcp", PORT, PORT)
            if exact and rule.remote_ip_prefix in left:
                left.discard(rule.remote_ip_prefix)
            elif clean:
                network.delete_security_group_rule(rule.id, ignore_missing=True)
        return left

    for prefix in sorted(missing(clean=True)):
        try:
            network.create_security_group_rule(
                security_group_id=group.id,
                direction="ingress",
                ether_type="IPv4",
                protocol="tcp",
                port_range_min=PORT,
                port_range_max=PORT,
                remote_ip_prefix=prefix,
            )
        except ConflictException:
            # Another member was first, which is what we want. A full quota is a conflict too, but leaves no rule.
            if prefix in missing(clean=False):
                raise
    for port in list(network.ports(device_id=server_id)):
        current = list(port.security_group_ids or [])
        if port.is_port_security_enabled is not False and group.id not in current:
            network.update_port(port.id, security_groups=[*current, group.id])


def detach(conn, server_id: str, project_id: str) -> None:
    """Take a server that is no longer managed out of the group. The group belongs to the other instances."""
    groups = {
        group.id
        for group in conn.network.security_groups(name=NAME, project_id=project_id)
        if group.name == NAME and group.description == DESCRIPTION and group.project_id == project_id
    }
    for port in list(conn.network.ports(device_id=server_id)) if groups else ():
        current = list(port.security_group_ids or [])
        if groups & set(current):
            conn.network.update_port(port.id, security_groups=[item for item in current if item not in groups])
