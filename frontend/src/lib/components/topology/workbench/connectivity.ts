import type { PortInfo } from '$lib/types/networks';
import type { SecurityGroup, SecurityGroupRule } from '$lib/types/securityGroup';
import type { TopologyData } from '$lib/types/topology';

export type Port = Omit<PortInfo, 'fixed_ips'> & {
	fixed_ips: { ip_address: string; subnet_id?: string }[];
	admin_state_up?: boolean | null;
	port_security_enabled?: boolean | null;
	device_id?: string;
};
export type Policy = { ports: Port[]; security_groups: SecurityGroup[] };
export type Endpoint = { port: Port; ip: string; groups: SecurityGroup[] };
export type Verdict = 'allow' | 'blocked' | 'unknown';
export type Result = { path: 'local' | 'router' | 'unknown'; egress: Verdict; ingress: Verdict; verdict: Verdict };

function ipv4(ip: string): number | undefined {
	const octets = ip.split('.');
	if (octets.length !== 4 || octets.some(x => !/^\d{1,3}$/.test(x) || Number(x) > 255)) return;
	return octets.reduce((n, x) => n * 256 + Number(x), 0);
}
export function contains(prefix: string, ip: string): boolean | undefined {
	const [addr, bits, extra] = prefix.split('/');
	const a = ipv4(addr), b = ipv4(ip);
	if (a === undefined || b === undefined || extra !== undefined || (bits !== undefined && !/^\d{1,2}$/.test(bits))) return;
	const length = bits === undefined ? 32 : Number(bits);
	if (length > 32) return;
	const range = 2 ** (32 - length);
	return Math.floor(a / range) === Math.floor(b / range);
}
function matches(rule: SecurityGroupRule, remote: Endpoint, service: number, protocol: 'tcp' | 'udp'): boolean | undefined {
	if (rule.ethertype !== 'IPv4') return false;
	const number = protocol === 'tcp' ? '6' : '17';
	if (rule.protocol && ![protocol, number].includes(String(rule.protocol).toLowerCase())) return false;
	if (rule.port_range_min !== null && service < rule.port_range_min) return false;
	if (rule.port_range_max !== null && service > rule.port_range_max) return false;
	if (rule.remote_group_id) {
		if (remote.port.port_security_enabled !== true || !remote.port.security_group_ids) return;
		if (!remote.port.security_group_ids.includes(rule.remote_group_id)) return false;
	}
	return rule.remote_ip_prefix ? contains(rule.remote_ip_prefix, remote.ip) : true;
}
function policy(local: Endpoint, remote: Endpoint, direction: string, service: number, protocol: 'tcp' | 'udp'): Verdict {
	if (local.port.port_security_enabled === false) return 'allow';
	if (local.port.port_security_enabled !== true || !local.port.security_group_ids?.length) return 'unknown';
	const rules = new Map(local.groups.map(g => [g.id, g.rules]));
	let incomplete = false;
	for (const id of local.port.security_group_ids) {
		const group = rules.get(id);
		if (!group) { incomplete = true; continue; }
		for (const rule of group) if (rule.direction === direction) {
			const match = matches(rule, remote, service, protocol);
			if (match === true) return 'allow';
			if (match === undefined) incomplete = true;
		}
	}
	return incomplete ? 'unknown' : 'blocked';
}

export function checkConnectivity(data: TopologyData, a: Endpoint, b: Endpoint, protocol: 'tcp' | 'udp', service: number): Result {
	const unknown: Result = { path: 'unknown', ingress: 'unknown', egress: 'unknown', verdict: 'unknown' };
	if (a.port.id === b.port.id || ipv4(a.ip) === undefined || ipv4(b.ip) === undefined || !Number.isInteger(service) || service < 1 || service > 65535) return unknown;
	const subnet = (endpoint: Endpoint) => {
		const network = data.networks.find(n => n.id === endpoint.port.network_id);
		const fixed = endpoint.port.fixed_ips.find(ip => ip.ip_address === endpoint.ip);
		const matches = network?.subnet_details.filter(s => fixed?.subnet_id ? s.id === fixed.subnet_id && contains(s.cidr, endpoint.ip) : fixed && contains(s.cidr, endpoint.ip));
		return matches?.length === 1 ? matches[0] : undefined;
	};
	const source = subnet(a), target = subnet(b);
	const path = !source || !target ? 'unknown' : source.id === target.id && a.port.network_id === b.port.network_id ? 'local' :
		data.routers.some(r => r.status === 'ACTIVE' && [[source.id, source.gateway_ip], [target.id, target.gateway_ip]].every(([id, address]) =>
			address && r.interface_ips.some(ip => ip.subnet_id === id && ip.ip_address === address))) ? 'router' : 'unknown';
	const egress = policy(a, b, 'egress', service, protocol), ingress = policy(b, a, 'ingress', service, protocol);
	const ports = [a.port, b.port];
	const down = ports.some(p => p.admin_state_up === false || p.status === 'DOWN');
	const up = ports.every(p => p.admin_state_up === true && p.status === 'ACTIVE');
	return { path, egress, ingress, verdict: down || egress === 'blocked' || ingress === 'blocked' ? 'blocked' :
		path !== 'unknown' && up && egress === 'allow' && ingress === 'allow' ? 'allow' : 'unknown' };
}
