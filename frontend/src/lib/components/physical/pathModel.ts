/** Pure projection of the admin physical-path wire model into host/NIC/switch rows and cable segments. */
import type { HostNic, PhysicalCable, PhysicalHost, PhysicalPath, PhysicalSwitchPort, PhysicalVnic, UplinkBasis } from '$lib/types/physicalPath';
import { cableTone, type CableTone } from './ports';

export interface CableRow { cable: PhysicalCable; switchName: string; port: PhysicalSwitchPort | null; tone: CableTone }
export interface NicRow { nic: HostNic; cables: CableRow[]; carries: UplinkBasis | null; anchor: string }
export interface HostRow { host: PhysicalHost; vnics: PhysicalVnic[]; nics: NicRow[]; bridges: string[]; anchor: string; carriagePorts: number | null }
export interface SwitchPortRow { port: PhysicalSwitchPort; anchor: string; cables: CableRow[] }
export interface SwitchColumn { id: string; name: string; state: string; declared: boolean; ports: SwitchPortRow[] }
export interface Segment { id: string; from: string; to: string; tone: CableTone | 'virtual'; title: string; animated: boolean }
export interface PathModel { hosts: HostRow[]; unplaced: PhysicalVnic[]; switches: SwitchColumn[]; segments: Segment[]; cables: CableRow[] }

export const nicAnchor = (hostId: string, name: string) => `nic:${hostId}:${name}`;
export const switchAnchor = (switchId: string, port: string) => `sw:${switchId}:${port}`;
export const vnicAnchor = (portId: string) => `vnic:${portId}`;
export const hostAnchor = (hostId: string) => `host:${hostId}`;

const BASIS_RANK: Record<UplinkBasis, number> = { declared: 0, bridge_member: 1, tunnel_address: 1, bridge_mac: 2, ovs_member: 3, unverified: 4 };

export function segmentLabel(vnic: PhysicalVnic): string {
	const segment = vnic.network.segments[0];
	if (!segment) return vnic.network.name ?? vnic.network.id;
	const kind = segment.network_type.toUpperCase();
	return segment.segmentation_id === null ? kind : `${kind} ${segment.segmentation_id}`;
}

export function buildPathModel(path: PhysicalPath): PathModel {
	const switchNames = new Map(path.switches.map((item) => [item.id, item.name]));
	const switchPorts = new Map(path.switches.flatMap((item) => item.ports.map((port) => [`${item.id}\u0000${port.name}`, port] as const)));
	const cableRows: CableRow[] = path.cables.map((cable) => ({
		cable,
		switchName: switchNames.get(cable.switch_id) ?? cable.switch_id,
		port: switchPorts.get(`${cable.switch_id}\u0000${cable.switch_port}`) ?? null,
		tone: cableTone(cable.evidence, cable.state, cable.conflict),
	}));
	const vnicsByHost = new Map<string, PhysicalVnic[]>();
	const unplaced: PhysicalVnic[] = [];
	for (const vnic of path.vnics) {
		if (vnic.host_id) vnicsByHost.set(vnic.host_id, [...(vnicsByHost.get(vnic.host_id) ?? []), vnic]);
		else unplaced.push(vnic);
	}
	const carriage = new Map((path.carriage ?? []).filter((row) => row.host_id).map((row) => [row.host_id!, row]));
	const hosts: HostRow[] = path.hosts.map((host) => {
		const vnics = vnicsByHost.get(host.id) ?? [];
		const carries = new Map<string, UplinkBasis>();
		for (const uplink of [...vnics.flatMap((vnic) => vnic.uplinks), ...(carriage.get(host.id)?.uplinks ?? [])]) {
			const current = carries.get(uplink.interface);
			if (!current || BASIS_RANK[uplink.basis] < BASIS_RANK[current]) carries.set(uplink.interface, uplink.basis);
		}
		const bridges = [...new Set(vnics.flatMap((vnic) => [vnic.integration_bridge, vnic.provider_bridge]).filter((name): name is string => Boolean(name)))];
		for (const item of host.virtual_interfaces) if (!bridges.includes(item.name) && item.name !== 'ovs-system') bridges.push(item.name);
		return {
			host,
			vnics,
			bridges,
			anchor: hostAnchor(host.id),
			carriagePorts: carriage.get(host.id)?.port_count ?? null,
			nics: host.nics
				.filter((nic) => nic.physical === true)
				.map((nic) => ({
					nic,
					anchor: nicAnchor(host.id, nic.name),
					carries: carries.get(nic.name) ?? null,
					cables: cableRows.filter((row) => row.cable.host_id === host.id && row.cable.host_interface === nic.name),
				})),
		};
	});
	const switches: SwitchColumn[] = path.switches.map((item) => ({
		id: item.id,
		name: item.name,
		state: item.state,
		declared: item.id.startsWith('declared:') || item.state === 'declared',
		ports: item.ports.map((port) => ({
			port,
			anchor: switchAnchor(item.id, port.name),
			cables: cableRows.filter((row) => row.cable.switch_id === item.id && row.cable.switch_port === port.name),
		})),
	}));
	const segments: Segment[] = [];
	for (const row of cableRows) {
		const active = (row.port?.rx_bytes_per_second ?? 0) > 0 || (row.port?.tx_bytes_per_second ?? 0) > 0;
		segments.push({
			id: row.cable.id,
			from: nicAnchor(row.cable.host_id, row.cable.host_interface),
			to: switchAnchor(row.cable.switch_id, row.cable.switch_port),
			tone: row.tone,
			title: `${row.cable.host_interface} ↔ ${row.switchName} ${row.cable.switch_port}`,
			animated: active,
		});
	}
	for (const host of hosts) {
		const carrying = host.nics.filter((nic) => nic.carries);
		const sources = path.subject.kind === 'network' ? [hostAnchor(host.host.id)] : host.vnics.map((vnic) => vnicAnchor(vnic.port_id));
		for (const source of sources) {
			for (const nic of carrying) segments.push({ id: `${source}>${nic.anchor}`, from: source, to: nic.anchor, tone: 'virtual', title: nic.nic.name, animated: false });
		}
	}
	return { hosts, unplaced, switches, segments, cables: cableRows };
}

/** Switch detail route; declared-only switches have no polled identity to open. */
export function switchHref(id: string): string | null {
	return id.startsWith('declared:') ? null : `/admin/infrastructure-topology/switches/${encodeURIComponent(id)}`;
}
