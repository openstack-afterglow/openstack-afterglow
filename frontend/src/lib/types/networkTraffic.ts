export const TRAFFIC_RANGES = ['1h', '6h', '24h', '7d'] as const;
export type TrafficRange = (typeof TRAFFIC_RANGES)[number];
export const TRAFFIC_SECTIONS = ['overview', 'peers', 'services', 'distribution', 'instances'] as const;
export type TrafficSection = (typeof TRAFFIC_SECTIONS)[number];

export interface TrafficNumbers {
	in_bytes: number;
	out_bytes: number;
	in_packets: number;
	out_packets: number;
	/** TCP connection attempts, and conversations of protocols without a handshake. */
	flows: number;
	unanswered: number;
	resets: number;
}

export interface TrafficMeta {
	range: TrafficRange;
	step_seconds: number;
	since: number;
	until: number;
	ports: number;
	ports_truncated: boolean;
	first_observed_at: number | null;
	geo_source: string;
	geo_attribution: string | null;
}

/** The largest entries; `rest` is the exact sum of the ones not listed. */
export interface Ranked<T> {
	items: (T & TrafficNumbers)[];
	count: number;
	rest: TrafficNumbers;
}

export type TrafficPoint = TrafficNumbers & Record<
	'at' | 'ipv4' | 'ipv6' | 'tcp' | 'udp' | 'icmp' | 'other' | 'internal' | 'external', number
>;

export interface TrafficOverview extends TrafficMeta {
	totals: TrafficNumbers & { peers: number };
	series: TrafficPoint[];
}

export type TrafficScope = 'internal' | 'external';
export interface TrafficPeer { address: string; scope: TrafficScope; country: string | null }
/** `unlisted`: traffic whose peer was folded away on the node to keep the counters small. */
export interface TrafficPeers extends TrafficMeta, Ranked<TrafficPeer> { unlisted: TrafficNumbers }

export type TrafficProtocol = 'tcp' | 'udp' | 'icmp' | 'other';
export interface TrafficService {
	service: string;
	protocol: TrafficProtocol;
	protocol_number: number;
	port: number | null;
	name: string | null;
	side: 'instance' | 'peer' | null;
}
export interface TrafficServices extends TrafficMeta, Ranked<TrafficService> {}

export interface TrafficDistribution extends TrafficMeta {
	families: Ranked<{ name: 'ipv4' | 'ipv6' | 'other' }>;
	protocols: Ranked<{ name: TrafficProtocol }>;
	scopes: Ranked<{ name: TrafficScope }>;
	countries: Ranked<{ country: string }>;
}

export interface TrafficInstances extends TrafficMeta {
	instances: Ranked<{ instance_id: string }>;
	networks: Ranked<{ network_id: string }>;
}

export interface TrafficReports {
	overview: TrafficOverview;
	peers: TrafficPeers;
	services: TrafficServices;
	distribution: TrafficDistribution;
	instances: TrafficInstances;
}

export interface TrafficTargets {
	instances: { id: string; name: string; network_ids: string[]; project_id: string }[];
	networks: { id: string; name: string; shared: boolean; instances: number }[];
	/** Bookable servers that only project managers may see. */
	withheld_instances?: number;
	projects?: { id: string; name: string }[];
}

export interface TrafficFilters {
	instance_id: string;
	network_id: string;
	direction: string;
	family: string;
	protocol: string;
	scope: string;
	port: string;
	peer: string;
	country: string;
}

export interface TrafficNodeState {
	host_id: string;
	state: 'on' | 'off' | 'paused' | 'tripped' | 'silent';
	paused: boolean;
	paused_by_config: boolean;
	last_report_at: number | null;
	taps: number | null;
	pps: number | null;
	sample: number | null;
	unstored: number | null;
}

export interface TrafficView {
	view_id: string;
	scope: 'all' | 'project' | 'network' | 'instance';
	target_id: string | null;
	expires_at: number;
	projects: number;
}
