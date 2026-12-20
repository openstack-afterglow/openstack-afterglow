/**
 * Per-port cable adjacency for the infrastructure inspector.
 *
 * Evidence only: LLDP links from the current observation snapshot and operator-declared cables
 * from the physical-path overview. A port without evidence keeps an empty peer list, which the
 * inspector renders as a dashed "unknown peer". Nothing here guesses a connection.
 */
import type { FabricEndpoint, InfrastructureTopologySnapshot, ObservedInterface, SwitchPort } from '$lib/types/infrastructureTopology';
import type { CableEvidence, PhysicalCableOverview } from '$lib/types/physicalPath';
import { cableTone, type CableTone } from '$lib/components/physical/ports';
import { naturalId } from './radialGraph';

export interface PortPeer {
	key: string;
	evidence: CableEvidence;
	tone: CableTone;
	conflict: boolean;
	/** The device at the far end of the cable and its port. */
	kind: 'host' | 'switch';
	ownerId: string;
	owner: string;
	port: string;
	speedMbps: number | null;
	operstate: string | null;
	vlans: string | null;
	/** Graph node that represents the far end, when the map draws it. */
	nodeId: string;
}
export interface HostNicRow { nic: ObservedInterface; peers: PortPeer[] }
export interface SwitchPortRow { key: string; name: string; port: SwitchPort | null; peers: PortPeer[] }

interface Index {
	hostName: (id: string) => string;
	switchName: (id: string) => string;
	nic: (hostId: string, name: string) => ObservedInterface | undefined;
	port: (deviceId: string, name: string, portId: string | null | undefined) => SwitchPort | undefined;
	conflicts: Set<string>;
}

function index(snapshot: InfrastructureTopologySnapshot, overview: PhysicalCableOverview | null): Index {
	const hosts = new Map(snapshot.hosts.map(host => [host.id, host]));
	const devices = new Map(snapshot.fabric.devices.map(device => [device.id, device.name]));
	for (const row of overview?.switches ?? []) if (!devices.has(row.id)) devices.set(row.id, row.name);
	const ports = new Map(snapshot.fabric.ports.map(port => [port.id, port]));
	return {
		hostName: id => hosts.get(id)?.name ?? id,
		switchName: id => devices.get(id) ?? id,
		nic: (hostId, name) => hosts.get(hostId)?.observation?.interfaces.find(item => item.name === name),
		port: (deviceId, name, portId) => {
			const resolved = portId ? ports.get(portId) : undefined;
			if (resolved?.device_id === deviceId) return resolved;
			// A name is only trusted when exactly one polled port of that device carries it.
			const named = snapshot.fabric.ports.filter(port => port.device_id === deviceId && port.name === name);
			return named.length === 1 ? named[0] : undefined;
		},
		conflicts: new Set((overview?.cables ?? []).filter(cable => cable.conflict).map(cable => cable.id)),
	};
}

function peer(at: Index, end: FabricEndpoint, portId: string | null | undefined, evidence: CableEvidence, state: string, conflict: boolean, key: string, vlans: string | null = null): PortPeer {
	const host = end.kind === 'host';
	const nic = host ? at.nic(end.id, end.port) : undefined, port = host ? undefined : at.port(end.id, end.port, portId);
	return {
		key, evidence, conflict, tone: cableTone(evidence, state, conflict), kind: end.kind, ownerId: end.id,
		owner: host ? at.hostName(end.id) : at.switchName(end.id), port: end.port,
		speedMbps: (host ? nic?.speed_mbps : port?.speed_mbps) ?? null, operstate: (host ? nic?.operstate : port?.operstate) ?? null,
		vlans, nodeId: `${end.kind}:${end.id}`,
	};
}

/** Physical NICs of one host, each with the switch ports that evidence says it is cabled to. */
export function hostAdjacency(snapshot: InfrastructureTopologySnapshot, overview: PhysicalCableOverview | null, hostId: string, verified = true): HostNicRow[] {
	const host = snapshot.hosts.find(item => item.id === hostId);
	const nics = (host?.observation?.interfaces ?? []).filter(item => item.physical === true).toSorted((a, b) => naturalId(a.name, b.name));
	const at = index(snapshot, overview), peers = new Map<string, PortPeer[]>();
	const push = (name: string, value: PortPeer) => { const rows = peers.get(name) ?? []; rows.push(value); peers.set(name, rows); };
	for (const link of snapshot.fabric.links) {
		for (const [near, far, farPort] of [[link.source, link.target, link.target_port_id], [link.target, link.source, link.source_port_id]] as const) {
			if (near.kind !== 'host' || near.id !== hostId || far.kind !== 'switch') continue;
			push(near.port, peer(at, far, farPort, 'lldp', verified ? link.state : 'stale', at.conflicts.has(link.id), link.id));
		}
	}
	for (const cable of overview?.cables ?? []) {
		if (cable.evidence !== 'operator_declared' || cable.host_id !== hostId) continue;
		push(cable.host_interface, peer(at, { kind: 'switch', id: cable.switch_id, port: cable.switch_port }, cable.switch_port_id, 'operator_declared', cable.state, cable.conflict, cable.id, cable.vlans));
	}
	return nics.map(nic => ({ nic, peers: (peers.get(nic.name) ?? []).toSorted((a, b) => naturalId(a.key, b.key)) }));
}

/** Ports of one switch with their evidenced peers: host NICs and LLDP switch-to-switch uplinks. */
export function switchAdjacency(snapshot: InfrastructureTopologySnapshot, overview: PhysicalCableOverview | null, deviceId: string, verified = true): SwitchPortRow[] {
	const at = index(snapshot, overview);
	const rows = new Map<string, SwitchPortRow>();
	for (const port of snapshot.fabric.ports.filter(item => item.device_id === deviceId).toSorted((a, b) => a.ifindex - b.ifindex || naturalId(a.id, b.id)))
		rows.set(port.id, { key: port.id, name: port.name, port, peers: [] });
	// Evidence may name a port the collector never polled: it stays visible under its own name.
	const row = (name: string, portId: string | null | undefined) => {
		const port = at.port(deviceId, name, portId), key = port?.id ?? `name:${name}`;
		if (!rows.has(key)) rows.set(key, { key, name, port: port ?? null, peers: [] });
		return rows.get(key)!;
	};
	for (const link of snapshot.fabric.links) {
		for (const [near, nearPort, far, farPort] of [[link.source, link.source_port_id, link.target, link.target_port_id], [link.target, link.target_port_id, link.source, link.source_port_id]] as const) {
			if (near.kind !== 'switch' || near.id !== deviceId) continue;
			row(near.port, nearPort).peers.push(peer(at, far, farPort, 'lldp', verified ? link.state : 'stale', at.conflicts.has(link.id), link.id));
		}
	}
	for (const cable of overview?.cables ?? []) {
		if (cable.evidence !== 'operator_declared' || cable.switch_id !== deviceId) continue;
		row(cable.switch_port, cable.switch_port_id).peers.push(peer(at, { kind: 'host', id: cable.host_id, port: cable.host_interface }, null, 'operator_declared', cable.state, cable.conflict, cable.id, cable.vlans));
	}
	return [...rows.values()];
}
