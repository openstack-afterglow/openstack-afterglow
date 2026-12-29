import type { TopologyData } from '$lib/types/topology';
import { contains } from './connectivity';

export type Kind = 'domain' | 'project' | 'network' | 'subnet' | 'instance' | 'router' | 'lb';
export interface Node { key: string; id: string; kind: Kind; name: string; detail?: string; status?: string; children: string[] }
export interface Cable { key: string; node: string; network: string; port?: string; subnet?: string; label: string }
export const PAGE_SIZE = 12;

export function buildWorkbench(data: TopologyData, scope: { project?: string | null; domain?: string | null } = {}) {
	const nodes = new Map<string, Node>();
	const parent = new Map<string, string>();
	const roots: string[] = [];
	const links = new Map<string, Cable[]>();
	const byDevice = new Map<string, Cable[]>();
	const subnetNet = new Map<string, string>();
	const networkById = new Map(data.networks.map(n => [n.id, n]));
	const ownership = new Map(data.networks.filter(n => n.project_id && n.domain_id).map(n => [n.project_id, n]));
	function add(kind: Kind, id: string, name: string, under?: string, detail?: string, status?: string) {
		const key = `${kind}:${id}`;
		if (!nodes.has(key)) {
			nodes.set(key, { key, id, kind, name, detail, status, children: [] });
			if (under) { parent.set(key, under); nodes.get(under)?.children.push(key); }
			else roots.push(key);
		}
		return key;
	}
	function project(id?: string | null) {
		const owner = id && ownership.get(id);
		const domain = owner ? owner.domain_id : id === scope.project ? scope.domain : null;
		const root = add('domain', domain ?? '', (owner ? owner.domain_name : null) || domain || '');
		return add('project', id ?? '', (owner ? owner.project_name : null) || id || '', root);
	}
	for (const n of data.networks) {
		const key = add('network', n.id, n.name, project(n.project_id), n.subnet_details.map(s => s.cidr).join(' · '), n.status);
		for (const s of n.subnet_details) {
			subnetNet.set(s.id, n.id);
			add('subnet', s.id, s.name || s.cidr, key, s.cidr);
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
	for (const i of data.instances) {
		const key = add('instance', i.id, i.name, project(i.project_id ?? scope.project), undefined, i.status);
		for (const ip of i.ip_addresses) if (ip.type !== 'floating') {
			const subnets = ip.network_id && networkById.get(ip.network_id)?.subnet_details.filter(s => contains(s.cidr, ip.addr));
			addCable(key, ip.network_id, ip.addr, ip.port_id ?? undefined, subnets && subnets.length === 1 ? subnets[0].id : undefined);
		}
	}
	for (const r of data.routers) {
		const key = add('router', r.id, r.name, project(r.project_id), undefined, r.status);
		for (const ip of r.interface_ips) addCable(key, subnetNet.get(ip.subnet_id), ip.ip_address, ip.subnet_id, ip.subnet_id);
		addCable(key, r.external_gateway_network_id, r.external_gateway_ips.join(', '));
	}
	for (const lb of data.load_balancers ?? []) {
		const key = add('lb', lb.id, lb.name, project(lb.project_id), undefined, lb.operating_status);
		addCable(key, lb.vip_network_id, lb.vip_address ?? '', lb.vip_port_id ?? undefined, lb.vip_subnet_id ?? undefined);
	}
	for (const node of nodes.values()) if (node.kind === 'project') {
		node.children = node.children.filter(key => !byDevice.has(key));
	}
	return { nodes, roots, parent, links, byDevice, subnetNet };
}
export type Workbench = ReturnType<typeof buildWorkbench>;

export function scene(model: Workbench, focus: string, page: number) {
	const item = model.nodes.get(focus);
	const network = item?.kind === 'network' ? item : item?.kind === 'subnet' ? model.nodes.get(model.parent.get(item.key) ?? '') : undefined;
	const cables = (network ? model.links.get(network.id) ?? [] : []).filter(c => item?.kind !== 'subnet' || c.subnet === item.id);
	const cableNodes = [...new Set(cables.map(c => c.node))];
	const keys = network ? cableNodes : item?.children ?? model.roots;
	const pages = Math.max(1, Math.ceil(keys.length / PAGE_SIZE));
	const current = Math.min(Math.max(0, page), pages - 1);
	const visible = keys.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);
	const shown = new Set(visible);
	return { item, network, keys: visible, pages, current, count: keys.length, cables: cables.filter(c => shown.has(c.node)) };
}

export const CARD_W = 196, CARD_H = 68, GRID = 16;
export type Point = { x: number; y: number };
const slotW = (switched: boolean) => switched ? 264 : 224;
const slotH = (switched: boolean) => switched ? 120 : 96;
export function position(index: number, switched: boolean, columns = 3): Point {
	return { x: 24 + index % columns * slotW(switched), y: (switched ? 180 : 28) + Math.floor(index / columns) * slotH(switched) };
}
/** The switch card sits centred above its peers. */
export function anchorPosition(columns = 3): Point {
	return { x: 24 + ((columns - 1) * slotW(true)) / 2, y: 28 };
}
/** Column count that shows `count` cards largest in the given surface; ties go to fewer columns. */
export function bestColumns(count: number, switched: boolean, width: number, height: number): number {
	if (!width || !height) return 3;
	let best = 1, zoom = 0;
	for (let columns = 1; columns <= Math.max(1, Math.min(count, 6)); columns++) {
		const last = position(columns - 1, switched, columns), bottom = position(Math.max(0, count - 1), switched, columns);
		const fit = Math.min(1.25, width / (last.x + CARD_W + 24), height / (bottom.y + CARD_H + 24));
		if (fit > zoom + .001) { best = columns; zoom = fit; }
	}
	return best;
}
/**
 * Orthogonal cable from the switch to a peer. A peer below the first row is reached through the
 * gap left of its card, so the cable never runs behind another card.
 */
export function cablePath(a: Point, b: Point, slot: number, gutter?: number) {
	const y = Math.max(a.y, b.y - 18 - (slot % 4) * 7);
	if (gutter === undefined) return `M ${a.x} ${a.y} V ${y} H ${b.x} V ${b.y}`;
	return `M ${a.x} ${a.y} V ${a.y + 12 + (slot % 6) * 5} H ${gutter} V ${y} H ${b.x} V ${b.y}`;
}
