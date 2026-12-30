import type { FloatingIpInfo } from '$lib/types/networks';
import type { TopologyData } from '$lib/types/topology';
import { contains } from './connectivity';
import type { Link } from './route';

export type Kind = 'network' | 'subnet' | 'instance' | 'router' | 'lb' | 'fip';
/** How a device is drawn. External and shared networks form the backbone tier above every project. */
export type Shape = 'external' | 'shared' | 'switch' | 'router' | 'server' | 'database' | 'balancer' | 'floating';
export interface Node {
	key: string; id: string; kind: Kind; shape: Shape; name: string; detail?: string; status?: string;
	project: string; children: string[];
	/** Floating addresses that reach this device, or that this external network hands out. */
	floating: string[];
}
/** One device interface on one network. `label` is its address and is only shown on demand. */
export interface Cable { key: string; node: string; network: string; port?: string; subnet?: string; label: string }
/**
 * Where a floating IP leads. `router` is set only when exactly one visible router connects its
 * external network to the subnet of the fixed address; otherwise the path stays open.
 */
export interface FloatingPath { ip: FloatingIpInfo; external?: string; router?: string; network?: string; device?: string; cables: string[] }
/** Chips on a card, top to bottom. `more` counts the floating IPs that did not fit. */
export interface Dock { keys: string[]; more: number }
const MAX_FLOATING_CHIPS = 5;

export interface Owner { id: string; name: string | null; domainId: string | null; domainName: string | null; deleted: boolean }
export interface OwnerNames { project?: string | null; projectName?: string | null; domain?: string | null; domainName?: string | null }

/**
 * Names come from the response (administrators) or the signed-in project (users). A network that
 * another project shares with a user carries no owner name: it stays unnamed instead of guessed.
 */
function buildOwners(data: TopologyData, scope: OwnerNames) {
	const owners = new Map<string, Owner>();
	for (const row of [...data.networks, ...(data.owners ?? [])]) {
		if (!row.project_id || !(row.owner_status || row.project_name || row.domain_id)) continue;
		owners.set(row.project_id, {
			id: row.project_id, name: row.project_name || null, domainId: row.domain_id || null, domainName: row.domain_name || null,
			deleted: row.owner_status === 'deleted_project',
		});
	}
	if (scope.project && !owners.get(scope.project)?.name) {
		owners.set(scope.project, { id: scope.project, name: scope.projectName || null, domainId: scope.domain || null, domainName: scope.domainName || null, deleted: false });
	}
	return owners;
}

export function buildWorkbench(data: TopologyData, scope: OwnerNames = {}, showFloating = true) {
	const nodes = new Map<string, Node>();
	const parent = new Map<string, string>();
	const links = new Map<string, Cable[]>();
	const byDevice = new Map<string, Cable[]>();
	const subnetNet = new Map<string, string>();
	/** Load balancers are badges on the switch that holds their VIP. */
	const balancers = new Map<string, string[]>();
	const members = new Map<string, string[]>();
	const floating = new Map<string, FloatingPath>();
	/** Floating IPs of a device, or all of an external network with the unattached ones first. */
	const floatingOf = new Map<string, string[]>();
	const docks = new Map<string, Dock>();
	const owners = buildOwners(data, scope);
	const networkById = new Map(data.networks.map(n => [n.id, n]));
	function add(kind: Kind, shape: Shape, id: string, name: string, project?: string | null, rest: Partial<Node> = {}) {
		const key = `${kind}:${id}`;
		if (!nodes.has(key)) nodes.set(key, { key, id, kind, shape, name, project: project ?? '', children: [], floating: [], ...rest });
		return key;
	}
	for (const n of data.networks) {
		const key = add('network', n.is_external ? 'external' : n.is_shared ? 'shared' : 'switch', n.id, n.name, n.project_id, {
			detail: n.subnet_details.map(s => s.cidr).join(' · '), status: n.status,
		});
		for (const s of n.subnet_details) {
			subnetNet.set(s.id, n.id);
			const child = add('subnet', 'switch', s.id, s.name || s.cidr, n.project_id, { detail: s.cidr });
			parent.set(child, key);
			nodes.get(key)!.children.push(child);
		}
	}
	function addCable(node: string, network?: string | null, label = '', port = '', subnet?: string) {
		if (!network || !nodes.has(`network:${network}`)) return;
		const key = `${node}/${network}/${port || label}`;
		const cable = { key, node, network, port: port || undefined, subnet, label };
		const set = links.get(network) ?? [];
		const device = byDevice.get(node) ?? [];
		if (device.some(c => c.key === key)) return;
		set.push(cable); device.push(cable);
		links.set(network, set); byDevice.set(node, device);
	}
	const portOwner = new Map<string, string>();
	for (const i of data.instances) {
		const key = add('instance', i.is_database ? 'database' : 'server', i.id, i.name, i.project_id ?? scope.project, { status: i.status });
		for (const ip of i.ip_addresses) {
			if (ip.type === 'floating') { nodes.get(key)!.floating.push(ip.addr); continue; }
			if (ip.port_id) portOwner.set(ip.port_id, key);
			const subnets = ip.network_id && networkById.get(ip.network_id)?.subnet_details.filter(s => contains(s.cidr, ip.addr));
			addCable(key, ip.network_id, ip.addr, ip.port_id ?? undefined, subnets && subnets.length === 1 ? subnets[0].id : undefined);
		}
	}
	for (const r of data.routers) {
		const key = add('router', 'router', r.id, r.name, r.project_id, { status: r.status });
		for (const ip of r.interface_ips) addCable(key, subnetNet.get(ip.subnet_id), ip.ip_address, ip.subnet_id, ip.subnet_id);
		addCable(key, r.external_gateway_network_id, r.external_gateway_ips.join(', '));
	}
	for (const lb of data.load_balancers ?? []) {
		const key = add('lb', 'balancer', lb.id, lb.name, lb.project_id, { status: lb.operating_status });
		if (lb.vip_port_id) portOwner.set(lb.vip_port_id, key);
		addCable(key, lb.vip_network_id, lb.vip_address ?? '', lb.vip_port_id ?? undefined, lb.vip_subnet_id ?? undefined);
		if (lb.vip_network_id && nodes.has(`network:${lb.vip_network_id}`)) {
			balancers.set(lb.vip_network_id, [...(balancers.get(lb.vip_network_id) ?? []), key]);
			parent.set(key, `network:${lb.vip_network_id}`);
		}
		members.set(key, [...new Set(lb.members.map(m => `instance:${m.server_id}`).filter(member => nodes.has(member)))]);
	}
	for (const ip of data.floating_ips) {
		const device = nodes.get((ip.port_id && portOwner.get(ip.port_id)) || `instance:${ip.instance_id}`);
		for (const node of [device, nodes.get(`network:${ip.floating_network_id}`)]) {
			if (node && !node.floating.includes(ip.floating_ip_address)) node.floating.push(ip.floating_ip_address);
		}
	}
	for (const [network, keys] of balancers) docks.set(`network:${network}`, { keys: [...keys], more: 0 });
	const docked = new Map<string, string[]>();
	const byAddress = data.floating_ips.toSorted((a, b) => Number(!!a.port_id) - Number(!!b.port_id) || a.floating_ip_address.localeCompare(b.floating_ip_address, undefined, { numeric: true }));
	for (const ip of byAddress) {
		const key = add('fip', 'floating', ip.id, ip.floating_ip_address, ip.project_id, { detail: ip.fixed_ip_address ?? undefined, status: ip.status });
		const path = floatingPath(ip);
		floating.set(key, path);
		for (const at of [path.device, path.external]) if (at) floatingOf.set(at, [...(floatingOf.get(at) ?? []), key]);
		const card = path.device ? parent.get(path.device) ?? path.device : path.external;
		if (!card) continue;
		parent.set(key, card);
		docked.set(card, [...(docked.get(card) ?? []), key]);
	}
	if (showFloating) for (const [card, keys] of docked) {
		const fits = keys.length <= MAX_FLOATING_CHIPS ? keys.length : MAX_FLOATING_CHIPS - 1;
		docks.set(card, { keys: [...(docks.get(card)?.keys ?? []), ...keys.slice(0, fits)], more: keys.length - fits });
	}
	return { nodes, parent, links, byDevice, subnetNet, balancers, members, owners, floating, floatingOf, docks };

	function floatingPath(ip: FloatingIpInfo): FloatingPath {
		const known = (key: string) => nodes.has(key) ? key : undefined;
		const external = known(`network:${ip.floating_network_id}`);
		const device = (ip.port_id ? portOwner.get(ip.port_id) : undefined) ?? known(`instance:${ip.instance_id}`);
		const cables = (device && byDevice.get(device)) || [];
		const cable = cables.find(c => c.port === ip.port_id && c.label === ip.fixed_ip_address) ?? cables.find(c => !!ip.port_id && c.port === ip.port_id)
			?? cables.find(c => !!ip.fixed_ip_address && c.label === ip.fixed_ip_address);
		const path: FloatingPath = { ip, external, device, cables: [] };
		if (!device || !cable) return path;
		path.network = `network:${cable.network}`;
		const subnets = networkById.get(cable.network)?.subnet_details.filter(s => !!ip.fixed_ip_address && contains(s.cidr, ip.fixed_ip_address)) ?? [];
		const subnet = subnets.length === 1 ? subnets[0].id : cable.subnet;
		const routers = data.routers.filter(r => r.external_gateway_network_id === ip.floating_network_id && r.interface_ips.some(i => i.subnet_id === subnet));
		if (external && routers.length === 1) {
			path.router = `router:${routers[0].id}`;
			path.cables.push(`${path.router}/${ip.floating_network_id}`, `${path.router}/${cable.network}`);
		}
		if (!parent.has(device)) path.cables.push(linkKey(cable));
		return path;
	}
}
export type Workbench = ReturnType<typeof buildWorkbench>;

/** Devices with a card of their own. A load balancer without a visible VIP network keeps a card too. */
export function cardsOf(model: Workbench): Node[] {
	return [...model.nodes.values()].filter(n => n.kind !== 'fip' && !model.parent.has(n.key));
}
/** The card that shows a node: a subnet or a docked load balancer is found on its switch, a floating IP on its owner. */
export function cardKey(model: Workbench, key: string): string {
	return model.parent.get(key) ?? key;
}

export const linkKey = (c: Cable) => `${c.node}/${c.network}`;
/** Cables that are drawn. Several interfaces of one device on one network share a single line. */
export function linksOf(model: Workbench): Link[] {
	const links = new Map<string, Link>();
	for (const cables of model.links.values()) for (const c of cables) if (!model.parent.has(c.node)) {
		links.set(linkKey(c), { key: linkKey(c), net: c.network, from: `network:${c.network}`, to: c.node, router: c.node.startsWith('router:') });
	}
	return [...links.values()];
}

export interface Focus { cables: Set<string>; notes: Map<string, string[]> }
/**
 * What selecting (or pointing at) a device lights up: its cables, and for every device at the other
 * end the address used on that link. The address is written inside the neighbour's own card, so
 * labels cannot pile up on a busy network.
 */
export function focusOf(model: Workbench, key: string): Focus | null {
	const node = model.nodes.get(key);
	if (!node) return null;
	const cables = new Set<string>(), notes = new Map<string, string[]>();
	const note = (at: string, text = '') => {
		const list = notes.get(at) ?? [];
		if (text && !list.includes(text)) list.push(text);
		notes.set(at, list);
	};
	note(cardKey(model, key));
	const follow = ({ external, router, network, cables: path }: FloatingPath, address: string) => {
		for (const cable of path) cables.add(cable);
		if (router && external) { note(external, address); note(router); }
		if (network) note(network);
	};
	const floating = model.floating.get(key);
	if (floating) {
		follow(floating, node.name);
		if (floating.device) note(cardKey(model, floating.device), floating.ip.fixed_ip_address ?? '');
		return { cables, notes };
	}
	const network = node.kind === 'network' ? node.id : node.kind === 'subnet' ? model.subnetNet.get(node.id) : undefined;
	for (const c of (network ? model.links.get(network) : model.byDevice.get(key)) ?? []) {
		if (node.kind === 'subnet' && c.subnet !== node.id) continue;
		cables.add(linkKey(c));
		if (!network) note(`network:${c.network}`, c.label);
		else if (!model.parent.has(c.node)) note(c.node, c.label);
	}
	if (!network) for (const fip of model.floatingOf.get(key) ?? []) follow(model.floating.get(fip)!, model.nodes.get(fip)!.name);
	const vip = model.byDevice.get(key)?.map(c => c.network) ?? [];
	for (const member of model.members.get(key) ?? []) {
		note(member);
		for (const c of model.byDevice.get(member) ?? []) if (vip.includes(c.network)) { cables.add(linkKey(c)); note(member, c.label); }
	}
	return { cables, notes };
}

export function search(model: Workbench, query: string, name: (node: Node) => string): Node[] {
	const term = query.trim().toLowerCase();
	if (!term) return [];
	return [...model.nodes.values()].filter(n => [name(n), n.detail, n.id, ...n.floating, ...(model.byDevice.get(n.key) ?? []).map(c => c.label)]
		.some(v => v?.toLowerCase().includes(term)));
}
