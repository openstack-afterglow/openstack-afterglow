import type { MockupProfileId } from '$lib/mockup/contracts';
import type { Ranked, TrafficNodeState, TrafficNumbers, TrafficPoint, TrafficRange } from '$lib/types/networkTraffic';

/** Example numbers for the tutorial and for page checks. They are computed, never recorded from a network. */
const SPAN: Record<TrafficRange, [number, number]> = { '1h': [3600, 300], '6h': [21600, 300], '24h': [86400, 900], '7d': [604800, 3600] };
const NETWORKS = [
	{ id: 'mock-net-private', name: 'sample-private', shared: false },
	{ id: 'mock-net-data', name: 'sample-data', shared: false },
	{ id: 'mock-net-public', name: 'public_provider', shared: true },
];
const INSTANCES = [
	{ id: 'mock-instance-1', name: 'sample-project-alpha', network_ids: ['mock-net-private', 'mock-net-public'], weight: 0.52 },
	{ id: 'mock-instance-2', name: 'sample-project-beta-with-a-rather-long-instance-name', network_ids: ['mock-net-private'], weight: 0.27 },
	{ id: 'mock-instance-3', name: 'sample-ci-runner', network_ids: ['mock-net-private', 'mock-net-data'], weight: 0.21 },
];
const PEERS: [string, 'internal' | 'external', string | null, number, number][] = [
	// address, scope, country, share, instance traffic direction (share received)
	['203.0.113.24', 'external', 'KR', 0.21, 0.12], ['198.51.100.7', 'external', 'US', 0.16, 0.7], ['2001:db8:85a3:1234:5678:8a2e:370:7334', 'external', 'JP', 0.12, 0.3],
	['10.0.4.18', 'internal', null, 0.11, 0.5], ['192.0.2.150', 'external', 'DE', 0.08, 0.2], ['10.0.4.31', 'internal', null, 0.07, 0.8], ['198.51.100.201', 'external', 'SG', 0.05, 0.15],
	['203.0.113.77', 'external', 'KR', 0.04, 0.1], ['192.0.2.9', 'external', 'NL', 0.03, 0.4], ['2001:db8::53', 'external', 'US', 0.02, 0.5], ['198.51.100.40', 'external', 'FR', 0.01, 0.6],
];
const SERVICES: ['tcp' | 'udp' | 'icmp', number, number | null, string | null, 'instance' | 'peer' | null, number][] = [
	['tcp', 6, 443, 'HTTPS', 'instance', 0.41], ['tcp', 6, 443, 'HTTPS', 'peer', 0.22], ['tcp', 6, 5432, 'PostgreSQL', 'peer', 0.13], ['udp', 17, 443, 'QUIC', 'instance', 0.09],
	['tcp', 6, 22, 'SSH', 'instance', 0.05], ['tcp', 6, 6443, 'Kubernetes API', 'instance', 0.04], ['udp', 17, 53, 'DNS', 'peer', 0.02], ['tcp', 6, 9100, 'Node exporter', 'instance', 0.02],
	['tcp', 6, null, null, null, 0.015], ['icmp', 1, null, null, null, 0.005],
];
const START = Date.parse('2026-07-09T00:00:00Z') / 1000;

const numbers = (bytes: number, received = 0.35, unanswered = 0.02): TrafficNumbers => ({
	in_bytes: Math.round(bytes * received), out_bytes: Math.round(bytes * (1 - received)), in_packets: Math.round((bytes * received) / 700), out_packets: Math.round((bytes * (1 - received)) / 1100),
	flows: Math.round(bytes / 90_000), unanswered: Math.round((bytes / 90_000) * unanswered), resets: Math.round(bytes / 4_000_000),
});
const none = (): TrafficNumbers => numbers(0);
const ranked = <T>(items: (T & TrafficNumbers)[], count = items.length, rest = none()): Ranked<T> => ({ items: items.toSorted((a, b) => b.in_bytes + b.out_bytes - a.in_bytes - a.out_bytes), count, rest });

function report(section: string, params: URLSearchParams) {
	const range = (params.get('range') ?? '24h') as TrafficRange;
	const [span, step] = SPAN[range] ?? SPAN['24h'];
	const one = (name: string) => params.get(name);
	const instances = INSTANCES.filter(row => (!one('instance_id') || row.id === one('instance_id')) && (!one('network_id') || row.network_ids.includes(one('network_id')!)));
	const peers = PEERS.filter(row => (!one('peer') || row[0] === one('peer')) && (!one('country') || row[2] === one('country')) && (!one('scope') || row[1] === one('scope')) && (!one('family') || row[0].includes(':') === (one('family') === '6')));
	const services = SERVICES.filter(row => (!one('protocol') || row[0] === one('protocol')) && (!one('port') || String(row[2]) === one('port')));
	const named = (rows: number[]) => rows.reduce((sum, value) => sum + value, 0);
	const filtered = ['peer', 'country', 'scope', 'family'].some(one);
	const factor = named(instances.map(row => row.weight)) * (filtered ? named(peers.map(row => row[3])) : 1) * named(services.map(row => row[5]));
	const direct = (row: TrafficNumbers): TrafficNumbers => one('direction') === 'in' ? { ...row, out_bytes: 0, out_packets: 0 } : one('direction') === 'out' ? { ...row, in_bytes: 0, in_packets: 0 } : row;
	const series = Array.from({ length: span / step }, (_, index): TrafficPoint => {
		const at = START - span + (index + 1) * step;
		const day = Math.sin(((at % 86400) / 86400) * Math.PI * 2 - 1.2);
		const wave = 1 + 0.55 * day + 0.18 * Math.sin(index * 1.7) + (index % 23 === 11 ? 0.9 : 0);
		const row = direct(numbers(Math.max(0.1, wave) * 1_150_000 * step * factor, 0.3 + 0.1 * Math.sin(index / 5), index % 23 === 11 ? 0.3 : 0.02));
		const bytes = row.in_bytes + row.out_bytes;
		const six = one('family') === '6' ? 1 : one('family') === '4' ? 0 : 0.14;
		const inside = one('scope') === 'internal' ? 1 : one('scope') === 'external' ? 0 : 0.18;
		const part = (name: string) => named(services.filter(service => service[0] === name).map(service => service[5])) / Math.max(1e-9, named(services.map(service => service[5])));
		return { at, ...row, ipv4: bytes * (1 - six), ipv6: bytes * six, tcp: bytes * part('tcp'), udp: bytes * part('udp'), icmp: bytes * part('icmp'), other: 0, internal: bytes * inside, external: bytes * (1 - inside) };
	});
	const totals = series.reduce((sum, point) => { for (const key of Object.keys(sum) as (keyof TrafficNumbers)[]) sum[key] += point[key]; return sum; }, none());
	const bytes = totals.in_bytes + totals.out_bytes;
	const meta = { range, step_seconds: step, since: START - span + step, until: START, ports: instances.length, ports_truncated: false, first_observed_at: START - span + step, geo_source: 'offline_mmdb', geo_attribution: 'IP Geolocation by DB-IP (https://db-ip.com), CC BY 4.0' };
	const sum = (key: keyof TrafficPoint) => series.reduce((value, point) => value + point[key], 0);
	const peerShare = filtered ? 1 / Math.max(1e-9, named(peers.map(row => row[3]))) : 1;
	if (section === 'overview') return { ...meta, totals: { ...totals, peers: peers.length }, series };
	if (section === 'peers') return { ...meta, ...ranked(peers.map(([address, scope, country, share, received]) => ({ address, scope, country, ...direct(numbers(bytes * share * peerShare, received)) })), filtered ? peers.length : peers.length + 132, numbers(filtered ? 0 : bytes * 0.06)), unlisted: numbers(filtered ? 0 : bytes * 0.04) };
	if (section === 'services') {
		const share = 1 / Math.max(1e-9, named(services.map(row => row[5])));
		return { ...meta, ...ranked(services.map(([protocol, protocol_number, port, name, side, part]) => ({ service: `${protocol}:${protocol_number}:${port ?? 0}:${Number(side === 'instance')}`, protocol, protocol_number, port, name, side, ...direct(numbers(bytes * part * share, side === 'peer' ? 0.7 : 0.15)) }))) };
	}
	if (section === 'distribution') {
		const countries = new Map<string, number>();
		for (const [, , country, share] of peers) if (country) countries.set(country, (countries.get(country) ?? 0) + share * peerShare);
		const group = <T extends string>(names: T[]) => ranked(names.map(name => ({ name, ...numbers(sum(name as keyof TrafficPoint)) })).filter(row => row.in_bytes + row.out_bytes > 0));
		return { ...meta, families: group(['ipv4', 'ipv6']), protocols: group(['tcp', 'udp', 'icmp']), scopes: group(['external', 'internal']), countries: ranked([...countries].map(([country, share]) => ({ country, ...numbers(bytes * share) }))) };
	}
	const weight = named(instances.map(row => row.weight));
	const networks = NETWORKS.filter(network => (!one('network_id') || network.id === one('network_id')) && instances.some(row => row.network_ids.includes(network.id)));
	return {
		...meta,
		instances: ranked(instances.map(row => ({ instance_id: row.id, ...numbers((bytes * row.weight) / weight) }))),
		networks: ranked(networks.map((network, index) => ({ network_id: network.id, ...numbers(bytes * (networks.length === 1 ? 1 : [0.55, 0.15, 0.3][NETWORKS.indexOf(network)] ?? index)) }))),
	};
}

function targets(profile: MockupProfileId) {
	const project_id = 'mock-project-1';
	return {
		instances: INSTANCES.map(({ id, name, network_ids }) => ({ id, name, network_ids, project_id })),
		networks: NETWORKS.map(network => ({ ...network, instances: INSTANCES.filter(row => row.network_ids.includes(network.id)).length })),
		...(profile === 'admin' ? { projects: [{ id: project_id, name: 'sample-project' }] } : { withheld_instances: 0 }),
	};
}

const paused = new Set<string>();
const nodes = (): TrafficNodeState[] => ['sample-compute-1', 'sample-compute-2', 'sample-compute-3'].map((host_id, index) => ({
	host_id, state: index === 2 ? 'silent' : 'on', paused: paused.has(host_id), paused_by_config: false, last_report_at: index === 2 ? START - 5400 : START - 20,
	taps: [7, 4, 13][index], pps: [328, 13_643, 96][index], sample: 1, unstored: 0,
}));

export function mockNetworkTraffic(method: string, path: string, params: URLSearchParams, body: unknown, profile: MockupProfileId): unknown {
	if (path.startsWith('/api/v1/network-traffic/') && method === 'GET') {
		const rest = path.slice('/api/v1/network-traffic/'.length);
		if (rest === 'targets') return targets('on');
		if (rest === 'access-log') return { items: [{ at: '2026-07-08T05:12:00Z', username: 'sample-operator', scope: 'project', reason: 'Checking a reported connection failure' }] };
		if (rest.startsWith('report/')) return report(rest.slice(7), params);
	}
	if (profile !== 'admin' || !path.startsWith('/api/v1/admin/network-traffic/')) return undefined;
	const rest = path.slice('/api/v1/admin/network-traffic/'.length);
	if (method === 'GET' && rest === 'targets') return targets('admin');
	if (method === 'GET' && rest === 'nodes') return { items: nodes() };
	const node = /^nodes\/([^/]+)\/paused$/.exec(rest);
	if (method === 'PUT' && node) {
		if ((body as { paused?: boolean })?.paused) paused.add(node[1]);
		else paused.delete(node[1]);
		return null;
	}
	if (method === 'POST' && rest === 'views') {
		const { scope = 'all', target_id = null } = (body ?? {}) as { scope?: string; target_id?: string | null };
		return { view_id: 'mock-traffic-view-00000000000000', scope, target_id, expires_at: Math.floor(Date.now() / 1000) + 1800, projects: 1 };
	}
	const section = /^views\/[^/]+\/report\/([a-z]+)$/.exec(rest);
	return method === 'GET' && section ? report(section[1], params) : undefined;
}
