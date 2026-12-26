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
export type VlanSource = 'snmp' | 'lldp' | 'declared';
export type VlanBasis = 'q_bridge' | 'lldp_local' | 'lldp_host' | 'operator' | 'declared_cable';
export type VlanMode = 'access' | 'trunk' | 'hybrid';
/** VLAN lists are canonical range text ("1,100-110"); null means the source did not report that part. */
interface PortVlanFields {
	mode: VlanMode | null; access_vlan: number | null; native_vlan: number | null; pvid: number | null;
	untagged_vlans: string | null; tagged_vlans: string | null; member_vlans: string | null;
	source: VlanSource; basis: VlanBasis; state: 'fresh' | 'stale' | 'declared'; captured_at: number | null; conflict: boolean;
}
/** The merged view of a port. Absent/null on a port means "not collected", never "no VLAN". */
export interface PortVlan extends PortVlanFields { pvid_source: VlanSource | null; sources: VlanSource[] }
export interface PortVlanEvidence extends PortVlanFields {
	complete: boolean; declared_id?: string; declared_link_id?: string; note?: string | null;
	host_id?: string; host_interface?: string; truncated?: boolean;
}
export type VlanTagging = 'untagged' | 'tagged' | 'member' | 'pvid';
export interface VlanMembers { tagging: VlanTagging; source: VlanSource; ports: string[] }
export interface VlanRow { vlan_id: number; name: string | null; members: VlanMembers[] }
export interface VlanRangeRow extends VlanMembers { range: string }
export interface VlanCollection {
	snmp: { state: 'fresh' | 'stale' | 'error' | 'unmeasured' | 'unconfigured' | 'disabled' | 'unavailable' | 'not_target'; error: string | null; captured_at: number | null; membership: 'current' | 'static' | null; warnings: string[] };
	ports_total: number; ports_with_evidence: number; ports_by_source: Record<VlanSource, number>;
}
export interface PhysicalSwitchPort {
	id: string | null; device_id: string; name: string; alias?: string | null; ifindex?: number | null;
	speed_mbps?: number | null; operstate?: 'up' | 'down' | 'unknown'; state?: string | null; physical?: boolean | null;
	rx_bytes_per_second?: number | null; tx_bytes_per_second?: number | null;
	vlan?: PortVlan | null;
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
export interface SwitchDetailPort extends PhysicalSwitchPort { cables: PhysicalCable[]; uplinks: SwitchUplink[]; vlan_evidence?: PortVlanEvidence[] }
export interface SwitchDetail extends PathMeta {
	switch: { id: string; name: string; chassis_id: string | null; state: string; source: 'snmp' | 'lldp' | 'declared' };
	ports: SwitchDetailPort[]; uplinks: SwitchUplink[]; hosts: PhysicalHost[];
	attachments: Record<string, { device_id: string | null; device_owner: string; port_id: string | null; network_id: string | null; status: string | null }[]>;
	vlans?: VlanRow[]; vlan_ranges?: VlanRangeRow[]; vlan_collection?: VlanCollection;
	vlan_source: 'snmp' | 'lldp' | 'declared_only' | 'none';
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
export interface DeclaredPortVlan {
	id: string; switch_id: string; switch_port: string; mode: 'access' | 'trunk'; access_vlan: number | null; native_vlan: number | null;
	tagged_vlans: string | null; note: string | null; created_by_user_id: string; updated_by_user_id: string;
	created_at: string | null; updated_at: string | null;
}
export type DeclaredPortVlanInput = Pick<DeclaredPortVlan, 'switch_id' | 'switch_port' | 'mode' | 'access_vlan' | 'native_vlan' | 'tagged_vlans' | 'note'>;
