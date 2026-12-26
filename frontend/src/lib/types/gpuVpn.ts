export type VpnGatewayState = 'working' | 'action' | 'ready' | 'unsupported' | 'failed' | 'deleting';

export interface VpnResident {
	resident_id: string;
	name: string;
	ready: boolean;
	/** False means that the instance is reachable directly and needs no VPN. */
	enabled: boolean;
	required: boolean;
	manager_enabled: boolean;
	ports: number[];
	gateway_id: string | null;
	network_known: boolean;
	/** The viewer's own booking; null without one. */
	access: 'active' | 'scheduled' | null;
	address: string | null;
	ssh_command: string | null;
}

export interface VpnProfile {
	state: 'working' | 'ready' | 'blocked';
	last_error_code: string | null;
	resident_ids: string[];
	active: boolean;
	can_download: boolean;
	downloaded: boolean;
	file_outdated: boolean;
}

export interface VpnGateway {
	gateway_id: string;
	state: VpnGatewayState;
	last_error_code: string | null;
	unused: boolean;
	profile: VpnProfile | null;
}

export interface VpnOverview {
	/** False when Waygate is off or cannot enforce destinations: the feature is hidden. */
	available: boolean;
	/** False until an administrator has set the management network that private-only instances need. */
	private_only_available: boolean;
	can_manage: boolean;
	residents: VpnResident[];
	gateways: VpnGateway[];
}
