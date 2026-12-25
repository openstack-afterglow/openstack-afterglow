"""The Neutron side of the cluster connection: one security group per project, TCP 7777 from prepared instances only."""

NAME = "afterglow-gpu-shared-volumes"
DESCRIPTION = "Afterglow: shared volumes between prepared resident GPU instances"
PORT = 7777


def reconcile(conn, server_id: str, project_id: str, addresses: set[str]) -> None:
    """Idempotent. A lost answer can leave a second group; the oldest identifier wins and both allow the same."""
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
    for rule in list(network.security_group_rules(security_group_id=group.id, direction="ingress")):
        exact = (rule.protocol, rule.port_range_min, rule.port_range_max) == ("tcp", PORT, PORT)
        if exact and rule.remote_ip_prefix in wanted:
            wanted.discard(rule.remote_ip_prefix)
        else:
            network.delete_security_group_rule(rule.id, ignore_missing=True)
    for prefix in sorted(wanted):
        network.create_security_group_rule(
            security_group_id=group.id,
            direction="ingress",
            ether_type="IPv4",
            protocol="tcp",
            port_range_min=PORT,
            port_range_max=PORT,
            remote_ip_prefix=prefix,
        )
    for port in list(network.ports(device_id=server_id)):
        current = list(port.security_group_ids or [])
        if port.is_port_security_enabled is not False and group.id not in current:
            network.update_port(port.id, security_groups=[*current, group.id])
