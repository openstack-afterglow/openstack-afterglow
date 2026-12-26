import type { TopologyData } from '$lib/types/topology';

export type Kind = 'domain' | 'project' | 'network' | 'subnet' | 'instance' | 'router' | 'lb';
export interface Node { key: string; id: string; kind: Kind; name: string; detail?: string; status?: string; children: string[] }
export interface Cable { key: string; node: string; network: string; subnet?: string; label: string }
export const PAGE_SIZE = 12;

export function buildWorkbench(data: TopologyData, scope: { project?: string | null; domain?: string | null } = {}) {
	const nodes = new Map<string, Node>();
	const parent = new Map<string, string>();
	const roots: string[] = [];
	const links = new Map<string, Cable[]>();
	const byDevice = new Map<string, Cable[]>();
	const subnetNet = new Map<string, string>();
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
		const cable = { key, node, network, subnet, label };
		const set = links.get(network) ?? [];
		const device = byDevice.get(node) ?? [];
		if (device.some(c => c.key === key)) return;
		set.push(cable); device.push(cable);
		links.set(network, set); byDevice.set(node, device);
	}
	for (const i of data.instances) {
		const key = add('instance', i.id, i.name, project(i.project_id ?? scope.project), undefined, i.status);
		for (const ip of i.ip_addresses) if (ip.type !== 'floating') addCable(key, ip.network_id, ip.addr, ip.port_id ?? undefined);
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
	const cables = item?.kind === 'network' ? model.links.get(item.id) ?? [] : [];
	const cableNodes = [...new Set(cables.map(c => c.node))];
	const keys = item?.kind === 'network' ? cableNodes : item?.children ?? model.roots;
	const pages = Math.max(1, Math.ceil(keys.length / PAGE_SIZE));
	const current = Math.min(Math.max(0, page), pages - 1);
	const visible = keys.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);
	const shown = new Set(visible);
	return { item, keys: visible, pages, current, count: keys.length, cables: cables.filter(c => shown.has(c.node)) };
}

export const CARD_W = 196, CARD_H = 68, GRID = 16;
export type Point = { x: number; y: number };
export function position(index: number, switched: boolean): Point {
	return { x: 24 + index % 3 * (switched ? 264 : 224), y: (switched ? 180 : 28) + Math.floor(index / 3) * (switched ? 120 : 96) };
}
export function cablePath(a: Point, b: Point, slot: number) {
	const y = Math.max(a.y, b.y - 18 - (slot % 4) * 7);
	return `M ${a.x} ${a.y} V ${y} H ${b.x} V ${b.y}`;
}
