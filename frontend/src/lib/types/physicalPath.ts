/** Admin-only physical path wire model (backend app/services/physical_path.py). */
export type CableEvidence = 'lldp' | 'operator_declared';
export type UplinkBasis = 'declared' | 'tunnel_address' | 'bridge_member' | 'bridge_mac' | 'ovs_member' | 'unverified';
export interface PhysicalSegment { network_type: string; physical_network: string | null; segmentation_id: number | null }
export interface PhysicalNetworkView { id: string; name: string | null; mtu: number | null; external: boolean; shared: boolean; segments: PhysicalSegment[] }
export interface HostNic {
	name: string; mac: string | null; operstate: string; speed_mbps: number | null; mtu: number | null;
	master: string | null; physical: boolean | null; addresses: string[];
	rx_bytes_per_second: number | null; tx_bytes_per_second: number | null;
}
export interface PhysicalHost {
	id: string; name: string; role: string; observation_state: string;
	agent: { type: string | null; alive: boolean | null; bridge_mappings: Record<string, string>; tunnel_ip: string | null } | null;
	nics: HostNic[]; virtual_interfaces: HostNic[];
}
export interface PhysicalSwitchPort {
	id: string | null; device_id: string; name: string; alias?: string | null; ifindex?: number | null;
	speed_mbps?: number | null; operstate?: 'up' | 'down' | 'unknown'; state?: string | null; physical?: boolean | null;
	rx_bytes_per_second?: number | null; tx_bytes_per_second?: number | null;
}
export interface PhysicalCable {
	id: string; evidence: CableEvidence; state: string; host_id: string; host_interface: string;
	switch_id: string; switch_port: string; switch_port_id: string | null;
	physical_network: string | null; vlans: string | null; declared_link_id: string | null; conflict: boolean; note?: string | null;
}
export interface PhysicalSwitchSummary { id: string; name: string; state: string; ports: PhysicalSwitchPort[] }
export interface PhysicalVnic {
	port_id: string; name: string | null; mac: string | null; ips: string[]; status: string | null;
	device_owner: string | null; device_id: string | null; network: PhysicalNetworkView;
	binding_host: string | null; host_id: string | null; vif_type: string | null; vnic_type: string | null;
	tap: string | null; integration_bridge: string | null; provider_bridge: string | null; pci_slot: string | null;
	uplinks: { interface: string; basis: UplinkBasis }[];
}
export interface PathMeta { generated_at: number; fabric_state: string; observer_enabled: boolean; errors: string[] }
export interface PhysicalPath extends PathMeta {
	subject: { kind: 'instance' | 'network' | 'router'; id: string; name: string | null; network?: PhysicalNetworkView; external_network_id?: string | null };
	vnics: PhysicalVnic[]; vnics_truncated: boolean; hosts: PhysicalHost[]; cables: PhysicalCable[]; switches: PhysicalSwitchSummary[];
	carriage?: { host_id: string | null; binding_host: string | null; port_count: number; uplinks: PhysicalVnic['uplinks'] }[];
}
export interface SwitchUplink { id: string; evidence: 'lldp'; state: string; port: string; port_id: string | null; peer_switch_id: string; peer_switch_name: string; peer_port: string; peer_port_id: string | null }
export interface SwitchDetailPort extends PhysicalSwitchPort { cables: PhysicalCable[]; uplinks: SwitchUplink[] }
export interface SwitchDetail extends PathMeta {
	switch: { id: string; name: string; chassis_id: string | null; state: string; source: 'snmp' | 'lldp' | 'declared' };
	ports: SwitchDetailPort[]; uplinks: SwitchUplink[]; hosts: PhysicalHost[];
	attachments: Record<string, { device_id: string | null; device_owner: string; port_id: string | null; network_id: string | null; status: string | null }[]>;
	vlan_source: 'declared_only';
}
export interface SwitchIndexRow { id: string; name: string; chassis_id: string | null; state: string; port_count: number; ports_up: number; host_count: number; source: 'snmp' | 'lldp' | 'declared' }
/** Every evidenced host↔switch cable plus the switch index; the infrastructure map overlay. */
export interface PhysicalCableOverview extends PathMeta { cables: PhysicalCable[]; switches: SwitchIndexRow[] }
export interface DeclaredLink {
	id: string; host_id: string; host_interface: string; switch_id: string | null; switch_name: string | null; switch_port: string;
	physical_network: string | null; vlans: string | null; note: string | null; created_by_user_id: string; updated_by_user_id: string;
	created_at: string | null; updated_at: string | null;
}
export type DeclaredLinkInput = Pick<DeclaredLink, 'host_id' | 'host_interface' | 'switch_id' | 'switch_name' | 'switch_port' | 'physical_network' | 'vlans' | 'note'>;
