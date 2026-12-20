import type { HostNic, PhysicalCable, PhysicalHost, PhysicalPath, PhysicalSwitchPort, PortVlan, PortVlanEvidence, SwitchDetail, SwitchIndexRow, VlanRow, VlanTagging } from '$lib/types/physicalPath';
import { vlanRanges } from '$lib/components/physical/ports';
import type { MockupProfileId } from './contracts';

// Tutorial (admin profile) fixture for the physical-path views. Shapes follow a small OVS lab:
// 10G bond members cabled by LLDP, one operator-declared cable, one uncabled 1G NIC (unknown peer).
const BASE = '/api/v1/admin/physical-paths';
const CORE = 'switch:dms-core-sw1';
const NOW = 1_800_000_000;

const nic = (name: string, speed: number | null, extra: Partial<HostNic> = {}): HostNic => ({
	name, mac: null, operstate: 'up', speed_mbps: speed, mtu: 9000, master: 'bond0', physical: true, addresses: [],
	rx_bytes_per_second: 1_250_000, tx_bytes_per_second: 980_000, ...extra,
});
const host = (id: string, name: string, role: string, nics: HostNic[]): PhysicalHost => ({
	id, name, role, observation_state: 'fresh',
	agent: { type: 'Open vSwitch agent', alive: true, bridge_mappings: { physnet1: 'br-provider' }, tunnel_ip: null },
	nics, virtual_interfaces: [nic('bond0', 20_000, { physical: false, master: 'ovs-system' })],
});
const HOSTS: PhysicalHost[] = [
	host('compute:dms-compute1', 'dms-compute1', 'compute', [nic('ens1f0', 10_000), nic('ens1f1', 10_000), nic('eno1', 1000, { master: null, mtu: 1500, rx_bytes_per_second: 0, tx_bytes_per_second: 0 })]),
	host('compute:dms-compute2', 'dms-compute2', 'compute', [nic('ens1f0', 10_000), nic('ens1f1', 10_000), nic('eno1', null, { operstate: 'down', master: null, mtu: 1500, rx_bytes_per_second: null, tx_bytes_per_second: null })]),
];
// VLANs as the SNMP poller would report them (Q-BRIDGE-MIB): 10G server ports are trunks, the 1G
// ports are access ports, port 4 only carries the VLAN note of its operator-declared cable, and the
// unused ports 7-22 were never collected (shown as "not collected", never as VLAN 1).
const SNMP = { source: 'snmp', basis: 'q_bridge', state: 'fresh', captured_at: NOW - 120, conflict: false } as const;
const EMPTY = { mode: null, access_vlan: null, native_vlan: null, pvid: null, untagged_vlans: null, tagged_vlans: null, member_vlans: null } as const;
function vlanEvidence(index: number): PortVlanEvidence[] {
	if (index <= 3 || index >= 23) return [{ ...EMPTY, ...SNMP, mode: 'trunk', native_vlan: 1, pvid: 1, untagged_vlans: '1', tagged_vlans: index >= 23 ? '10,101-110' : '101-110', complete: true }];
	if (index === 4) return [{ ...EMPTY, source: 'declared', basis: 'declared_cable', state: 'declared', captured_at: null, conflict: false, member_vlans: '101-110', complete: false, declared_link_id: 'mock-declared-1' }];
	if (index <= 6) return [{ ...EMPTY, ...SNMP, mode: 'access', access_vlan: 10, pvid: 10, untagged_vlans: '10', complete: true }];
	return [];
}
function vlanOf(index: number): PortVlan | null {
	const [row] = vlanEvidence(index);
	if (!row) return null;
	const { complete: _complete, declared_link_id: _link, ...view } = row;
	return { ...view, pvid_source: row.pvid === null ? null : row.source, sources: [row.source] };
}
function vlanTable(ports: PhysicalSwitchPort[]): VlanRow[] {
	const rows = new Map<number, Map<string, string[]>>();
	for (const port of ports) {
		const vlan = port.vlan;
		if (!vlan) continue;
		for (const [tagging, text] of [['untagged', vlan.untagged_vlans], ['tagged', vlan.tagged_vlans], ['member', vlan.member_vlans]] as const) {
			for (const range of vlanRanges(text)) for (let id = range.from; id <= range.to; id++) {
				const members = rows.get(id) ?? new Map<string, string[]>();
				members.set(`${tagging}:${vlan.source}`, [...(members.get(`${tagging}:${vlan.source}`) ?? []), port.name]);
				rows.set(id, members);
			}
		}
	}
	const names: Record<number, string> = { 1: 'default', 10: 'mgmt', 101: 'provider-101' };
	return [...rows.entries()].sort((a, b) => a[0] - b[0]).map(([vlan_id, members]) => ({
		vlan_id, name: names[vlan_id] ?? null,
		members: [...members.entries()].sort().map(([key, list]) => ({ tagging: key.split(':')[0] as VlanTagging, source: key.split(':')[1] as PortVlan['source'], ports: list })),
	}));
}
const port = (index: number, extra: Partial<PhysicalSwitchPort> = {}): PhysicalSwitchPort => ({
	id: `${CORE}:if:${index}`, device_id: CORE, name: `Te1/0/${index}`, alias: null, ifindex: index, speed_mbps: 10_000,
	operstate: index <= 6 || index >= 23 ? 'up' : 'down', state: 'fresh', physical: true,
	rx_bytes_per_second: index <= 4 ? 1_100_000 + index * 90_000 : null, tx_bytes_per_second: index <= 4 ? 900_000 : null, ...extra,
});
const PORTS = Array.from({ length: 24 }, (_, i) => port(i + 1, { ...(i + 1 >= 5 && i + 1 <= 6 ? { speed_mbps: 1000 } : {}), vlan: vlanOf(i + 1) }));
const cable = (id: string, hostId: string, iface: string, index: number, declared = false): PhysicalCable => ({
	id, evidence: declared ? 'operator_declared' : 'lldp', state: declared ? 'declared' : 'fresh', host_id: hostId, host_interface: iface,
	switch_id: CORE, switch_port: `Te1/0/${index}`, switch_port_id: `${CORE}:if:${index}`,
	physical_network: declared ? 'physnet1' : null, vlans: declared ? '101-110' : null, declared_link_id: declared ? 'mock-declared-1' : null, conflict: false,
});
const CABLES = [
	cable('fabric-link:c1a', 'compute:dms-compute1', 'ens1f0', 1),
	cable('fabric-link:c1b', 'compute:dms-compute1', 'ens1f1', 2),
	cable('fabric-link:c2a', 'compute:dms-compute2', 'ens1f0', 3),
	cable('declared:mock-declared-1', 'compute:dms-compute2', 'ens1f1', 4, true),
];
const meta = { generated_at: NOW, fabric_state: 'available', observer_enabled: true, errors: [] as string[] };

function vnic(portId: string, hostId: string, extra: Partial<PhysicalPath['vnics'][number]> = {}): PhysicalPath['vnics'][number] {
	return {
		port_id: portId, name: null, mac: 'fa:16:3e:5a:10:22', ips: ['10.10.1.15'], status: 'ACTIVE', device_owner: 'compute:nova', device_id: 'mock',
		network: { id: 'mock-net', name: 'provider-101', mtu: 1500, external: false, shared: true, segments: [{ network_type: 'vlan', physical_network: 'physnet1', segmentation_id: 101 }] },
		binding_host: hostId.split(':')[1], host_id: hostId, vif_type: 'ovs', vnic_type: 'normal', tap: `tap${portId.slice(0, 11)}`,
		integration_bridge: 'br-int', provider_bridge: 'br-provider', pci_slot: null,
		uplinks: [{ interface: 'ens1f0', basis: 'bridge_mac' }, { interface: 'ens1f1', basis: 'bridge_mac' }], ...extra,
	};
}

function path(kind: 'instance' | 'network' | 'router', id: string): PhysicalPath {
	const hosts = kind === 'network' ? HOSTS : [HOSTS[0]];
	const ids = new Set(hosts.map((item) => item.id));
	const vnics = kind === 'network'
		? [vnic('4c1f0d2e-aaaa', HOSTS[0].id), vnic('9b2e7a10-bbbb', HOSTS[0].id), vnic('e07d3c55-cccc', HOSTS[1].id)]
		: kind === 'router'
			? [vnic('qg-7a1c2d3e-01', HOSTS[0].id, { name: 'qg-gateway', device_owner: 'network:router_gateway', ips: ['203.0.113.10'], network: { id: 'ext', name: 'public', mtu: 1500, external: true, shared: true, segments: [{ network_type: 'flat', physical_network: 'physnet1', segmentation_id: null }] } })]
			: [vnic('5f3b9c1a-dddd', HOSTS[0].id, { name: 'eth0' })];
	const cables = CABLES.filter((row) => ids.has(row.host_id));
	const used = new Set(cables.map((row) => row.switch_port));
	return {
		...meta,
		subject: { kind, id, name: null },
		vnics, vnics_truncated: false, hosts, cables,
		switches: [{ id: CORE, name: 'dms-core-sw1', state: 'fresh', ports: PORTS.filter((row) => used.has(row.name)) }],
		carriage: kind === 'network' ? hosts.map((item) => ({ host_id: item.id, binding_host: item.name, port_count: vnics.filter((row) => row.host_id === item.id).length, uplinks: vnics[0].uplinks })) : undefined,
	};
}

function switchDetail(): SwitchDetail {
	return {
		...meta,
		switch: { id: CORE, name: 'dms-core-sw1', chassis_id: '70:10:6f:aa:12:00', state: 'fresh', source: 'snmp' },
		ports: PORTS.map((row) => ({
			...row,
			cables: CABLES.filter((item) => item.switch_port === row.name),
			vlan_evidence: vlanEvidence(row.ifindex ?? 0),
			uplinks: row.ifindex === 24 ? [{ id: 'fabric-link:up', evidence: 'lldp' as const, state: 'fresh', port: row.name, port_id: row.id, peer_switch_id: 'switch:dms-spine-sw1', peer_switch_name: 'dms-spine-sw1', peer_port: 'Hu1/0/1', peer_port_id: null }] : [],
		})),
		uplinks: [],
		hosts: HOSTS,
		attachments: {
			'compute:dms-compute1': [{ device_id: 'vm-1', device_owner: 'compute:nova', port_id: 'p1', network_id: 'mock-net', status: 'ACTIVE' }, { device_id: 'vm-2', device_owner: 'compute:nova', port_id: 'p2', network_id: 'mock-net', status: 'ACTIVE' }, { device_id: 'r-1', device_owner: 'network:router_gateway', port_id: 'p3', network_id: 'ext', status: 'ACTIVE' }],
			'compute:dms-compute2': [{ device_id: 'vm-3', device_owner: 'compute:nova', port_id: 'p4', network_id: 'mock-net', status: 'ACTIVE' }],
		},
		vlans: vlanTable(PORTS),
		vlan_ranges: [],
		vlan_collection: {
			snmp: { state: 'fresh', error: null, captured_at: NOW - 120, membership: 'current', warnings: [] },
			ports_total: PORTS.length, ports_with_evidence: PORTS.filter((row) => row.vlan).length,
			ports_by_source: { snmp: PORTS.filter((row) => row.vlan?.source === 'snmp').length, lldp: 0, declared: PORTS.filter((row) => row.vlan?.source === 'declared').length },
		},
		vlan_source: 'snmp',
	};
}

const SWITCHES: SwitchIndexRow[] = [
	{ id: CORE, name: 'dms-core-sw1', chassis_id: '70:10:6f:aa:12:00', state: 'fresh', port_count: 24, ports_up: 8, host_count: 2, source: 'snmp' },
	{ id: 'switch:lldp:3f2a9c0d1e4b5a6978c0d1e2', name: 'dms-spine-sw1', chassis_id: '70:10:6f:bb:00:01', state: 'fresh', port_count: 0, ports_up: 0, host_count: 0, source: 'lldp' },
];

/** Admin profile only; undefined for every path this module does not own. */
export function mockPhysicalPaths(method: string, pathname: string, profile: MockupProfileId): unknown | undefined {
	if (profile !== 'admin' || method !== 'GET' || !pathname.startsWith(BASE)) return undefined;
	const rest = pathname.slice(BASE.length);
	const subject = rest.match(/^\/(instances|networks|routers)\/([^/]+)$/);
	if (subject) return path(({ instances: 'instance', networks: 'network', routers: 'router' } as const)[subject[1] as 'instances'], decodeURIComponent(subject[2]));
	if (rest === '/switches') return { ...meta, switches: SWITCHES };
	if (rest === '/cables') return { ...meta, cables: CABLES, switches: SWITCHES };
	if (rest === '/declared-links') return { items: [{ id: 'mock-declared-1', host_id: 'compute:dms-compute2', host_interface: 'ens1f1', switch_id: CORE, switch_name: null, switch_port: 'Te1/0/4', physical_network: 'physnet1', vlans: '101-110', note: 'LLDP disabled on this NIC', created_by_user_id: 'admin', updated_by_user_id: 'admin', created_at: null, updated_at: null }], error: null };
	if (rest.startsWith('/switches/')) return switchDetail();
	return undefined;
}
