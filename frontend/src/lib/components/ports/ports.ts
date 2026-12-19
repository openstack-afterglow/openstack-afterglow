export type PortKind = 'instance' | 'router' | 'dhcp' | 'external' | 'loadBalancer' | 'other';
export type PortState = 'up' | 'down' | 'unknown';
export interface PanelPort {
	id: string;
	label: string;
	kind: PortKind;
	state: PortState;
	status?: string;
	detail?: string;
	peer?: string;
	href?: string;
}

export function portState(status?: string | null): PortState {
	switch (status?.toUpperCase()) {
		case 'ACTIVE': case 'UP': return 'up';
		case 'DOWN': return 'down';
		default: return 'unknown';
	}
}

export function portKind(owner?: string | null): PortKind {
	if (owner?.startsWith('compute:')) return 'instance';
	if (owner === 'network:router_gateway') return 'external';
	if (owner?.startsWith('network:router') || owner === 'network:ha_router_replicated_interface') return 'router';
	if (owner === 'network:dhcp') return 'dhcp';
	if (owner && /octavia|loadbalancer/i.test(owner)) return 'loadBalancer';
	return 'other';
}

export function cablePath(x1: number, y1: number, x2: number, y2: number): string {
	const mid = (y1 + y2) / 2;
	return `M ${x1} ${y1} V ${mid} H ${x2} V ${y2}`;
}
