import type { HostNic, PhysicalPath, PortVlan, PortVlanEvidence, SwitchDetail } from '$lib/types/physicalPath';

const NONE = { mode: null, access_vlan: null, native_vlan: null, pvid: null, untagged_vlans: null, tagged_vlans: null, member_vlans: null, captured_at: null, conflict: false } as const;
export const evidence = (extra: Partial<PortVlanEvidence> = {}): PortVlanEvidence => ({ ...NONE, source: 'snmp', basis: 'q_bridge', state: 'fresh', captured_at: 1_800_000_000, complete: true, ...extra });
export const portVlan = (extra: Partial<PortVlan> = {}): PortVlan => ({ ...NONE, source: 'snmp', basis: 'q_bridge', state: 'fresh', captured_at: 1_800_000_000, pvid_source: 'snmp', sources: ['snmp'], ...extra });
/** Te1/0/1 access VLAN 20 (SNMP), Te1/0/2 declared trunk beside an LLDP PVID, Te1/0/3 not collected, Te1/0/48 SNMP trunk. */
const ACCESS = { mode: 'access', access_vlan: 20, pvid: 20, untagged_vlans: '20' } as const;
const DECLARED_TRUNK = { mode: 'trunk', native_vlan: 1, pvid: 1, untagged_vlans: '1', tagged_vlans: '100-110' } as const;
const SNMP_TRUNK = { mode: 'trunk', native_vlan: 1, pvid: 1, untagged_vlans: '1', tagged_vlans: '20,100-110' } as const;

export const nic = (name: string, extra: Partial<HostNic> = {}): HostNic => ({
	name, mac: '52:54:00:00:00:01', operstate: 'up', speed_mbps: 10_000, mtu: 9000, master: 'bond0', physical: true,
	addresses: [], rx_bytes_per_second: 450_000, tx_bytes_per_second: 660_000, ...extra,
});

/** Instance on cmp-1: eth0 LLDP-cabled to Te1/0/1, eth1 declared to Te1/0/2, eth3 down with no peer. */
export function instancePath(overrides: Partial<PhysicalPath> = {}): PhysicalPath {
	return {
		generated_at: 1_800_000_000, fabric_state: 'available', observer_enabled: true, errors: [],
		subject: { kind: 'instance', id: 'server-1', name: null },
		vnics: [{
			port_id: 'port-aaaaaaaaaaaa', name: 'web-nic', mac: 'fa:16:3e:00:00:01', ips: ['10.0.0.5'], status: 'ACTIVE',
			device_owner: 'compute:nova', device_id: 'server-1',
			network: { id: 'net-1', name: 'provider-101', mtu: 1500, external: false, shared: false, segments: [{ network_type: 'vlan', physical_network: 'physnet1', segmentation_id: 101 }] },
			binding_host: 'cmp-1', host_id: 'compute:cmp-1', vif_type: 'ovs', vnic_type: 'normal', tap: 'tapport-aaaaa',
			integration_bridge: 'br-int', provider_bridge: 'br-provider', pci_slot: null,
			uplinks: [{ interface: 'eth0', basis: 'bridge_mac' }, { interface: 'eth1', basis: 'declared' }],
		}],
		vnics_truncated: false,
		hosts: [{
			id: 'compute:cmp-1', name: 'cmp-1', role: 'compute', observation_state: 'fresh',
			agent: { type: 'Open vSwitch agent', alive: true, bridge_mappings: { physnet1: 'br-provider' }, tunnel_ip: '10.0.0.11' },
			nics: [nic('eth0'), nic('eth1'), nic('eth3', { operstate: 'down', speed_mbps: null, master: null, rx_bytes_per_second: null, tx_bytes_per_second: null })],
			virtual_interfaces: [nic('bond0', { physical: false, master: 'ovs-system' })],
		}],
		cables: [
			{ id: 'fabric-link:a', evidence: 'lldp', state: 'fresh', host_id: 'compute:cmp-1', host_interface: 'eth0', switch_id: 'switch:core1', switch_port: 'Te1/0/1', switch_port_id: 'switch:core1:if:1', physical_network: null, vlans: null, declared_link_id: null, conflict: false },
			{ id: 'declared:d1', evidence: 'operator_declared', state: 'declared', host_id: 'compute:cmp-1', host_interface: 'eth1', switch_id: 'switch:core1', switch_port: 'Te1/0/2', switch_port_id: 'switch:core1:if:2', physical_network: 'physnet1', vlans: '100-110', declared_link_id: 'd1', conflict: false },
		],
		switches: [{ id: 'switch:core1', name: 'Core One', state: 'fresh', ports: [
			{ id: 'switch:core1:if:1', device_id: 'switch:core1', name: 'Te1/0/1', speed_mbps: 10_000, operstate: 'up', rx_bytes_per_second: 10, tx_bytes_per_second: 20 },
			{ id: 'switch:core1:if:2', device_id: 'switch:core1', name: 'Te1/0/2', speed_mbps: 10_000, operstate: 'up' },
		] }],
		...overrides,
	};
}

export function switchDetail(): SwitchDetail {
	const path = instancePath();
	return {
		generated_at: 1_800_000_000, fabric_state: 'available', observer_enabled: true, errors: [],
		switch: { id: 'switch:core1', name: 'Core One', chassis_id: '00:11:22:33:44:55', state: 'fresh', source: 'snmp' },
		ports: [
			{ id: 'switch:core1:if:1', device_id: 'switch:core1', name: 'Te1/0/1', ifindex: 1, speed_mbps: 10_000, operstate: 'up', alias: 'cmp-1 eth0', rx_bytes_per_second: 450_000, tx_bytes_per_second: 660_000, cables: [path.cables[0]], uplinks: [], vlan: portVlan(ACCESS), vlan_evidence: [evidence(ACCESS)] },
			{
				id: 'switch:core1:if:2', device_id: 'switch:core1', name: 'Te1/0/2', ifindex: 2, speed_mbps: 10_000, operstate: 'up', cables: [path.cables[1]], uplinks: [],
				vlan: portVlan({ ...DECLARED_TRUNK, source: 'declared', basis: 'operator', state: 'declared', captured_at: null, pvid_source: 'lldp', sources: ['declared', 'lldp'] }),
				vlan_evidence: [
					evidence({ source: 'lldp', basis: 'lldp_host', pvid: 1, complete: false, host_id: 'compute:cmp-1', host_interface: 'eth1' }),
					evidence({ ...DECLARED_TRUNK, source: 'declared', basis: 'operator', state: 'declared', captured_at: null, declared_id: 'vlan-declared-2', note: 'uplink to rack B' }),
				],
			},
			{ id: 'switch:core1:if:3', device_id: 'switch:core1', name: 'Te1/0/3', ifindex: 3, speed_mbps: 0, operstate: 'down', cables: [], uplinks: [], vlan: null, vlan_evidence: [] },
			{ id: 'switch:core1:if:48', device_id: 'switch:core1', name: 'Te1/0/48', ifindex: 48, speed_mbps: 10_000, operstate: 'up', cables: [], uplinks: [{ id: 'fabric-link:b', evidence: 'lldp', state: 'fresh', port: 'Te1/0/48', port_id: 'switch:core1:if:48', peer_switch_id: 'switch:core2', peer_switch_name: 'Core Two', peer_port: 'Te1/0/48', peer_port_id: null }], vlan: portVlan(SNMP_TRUNK), vlan_evidence: [evidence(SNMP_TRUNK)] },
		],
		uplinks: [],
		hosts: path.hosts,
		attachments: { 'compute:cmp-1': [{ device_id: 'server-1', device_owner: 'compute:nova', port_id: 'p1', network_id: 'net-1', status: 'ACTIVE' }, { device_id: 'router-1', device_owner: 'network:router_gateway', port_id: 'p2', network_id: 'ext', status: 'ACTIVE' }] },
		vlans: [
			{ vlan_id: 1, name: 'default', members: [{ tagging: 'untagged', source: 'declared', ports: ['Te1/0/2'] }, { tagging: 'untagged', source: 'snmp', ports: ['Te1/0/48'] }] },
			{ vlan_id: 20, name: 'servers', members: [{ tagging: 'tagged', source: 'snmp', ports: ['Te1/0/48'] }, { tagging: 'untagged', source: 'snmp', ports: ['Te1/0/1'] }] },
			{ vlan_id: 100, name: null, members: [{ tagging: 'tagged', source: 'declared', ports: ['Te1/0/2'] }, { tagging: 'tagged', source: 'snmp', ports: ['Te1/0/48'] }] },
		],
		vlan_ranges: [{ range: '2000-4094', tagging: 'tagged', source: 'declared', ports: ['Te1/0/9'] }],
		vlan_collection: { snmp: { state: 'fresh', error: null, captured_at: 1_800_000_000, membership: 'current', warnings: [] }, ports_total: 4, ports_with_evidence: 3, ports_by_source: { snmp: 2, lldp: 1, declared: 1 } },
		vlan_source: 'snmp',
	};
}
