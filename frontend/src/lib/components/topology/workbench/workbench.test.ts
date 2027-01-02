import { describe, expect, it } from 'vitest';
import type { TopologyData, TopologyNetwork } from '$lib/types/topology';
import type { SecurityGroupRule } from '$lib/types/securityGroup';
import { checkConnectivity, type Endpoint } from './connectivity';
import { buildWorkbench, cardsOf, focusOf, linksOf, search } from './model';
import { frameBox, layout, overlaps, place, FRAME_TITLE, type Box } from './layout';
import { crossings, routeLinks, sharedLanes, type Route } from './route';
import { sampleTopology } from './fixtures';

function net(id: string, octet = 1): TopologyNetwork {
	return { id, name: id, status: 'ACTIVE', project_id: 'p', domain_id: 'd', is_external: false, is_shared: false,
		subnet_details: [{ id: `s-${id}`, name: '', cidr: `192.168.${octet}.0/24`, ip_version: 4, gateway_ip: `192.168.${octet}.1`, dhcp_enabled: true }] };
}
function topology(): TopologyData {
	return { networks: [net('a'), net('b', 2)], routers: [], instances: [], floating_ips: [] };
}
function address(id: string, network: string, ip: string, rules: SecurityGroupRule[]): Endpoint {
	return { ip, port: { id, name: id, network_id: network, device_owner: 'compute:nova', project_id: 'p', status: 'ACTIVE', fixed_ips: [{ ip_address: ip, subnet_id: `s-${network}` }], admin_state_up: true, port_security_enabled: true, security_group_ids: [id] },
		groups: [{ id, name: id, description: '', rules }] };
}
function rule(direction: string, remote_ip_prefix: string | null): SecurityGroupRule {
	return { id: direction, direction, protocol: 'tcp', port_range_min: 443, port_range_max: 443, remote_ip_prefix, remote_group_id: null, ethertype: 'IPv4' };
}
function pair() {
	return [address('x', 'a', '192.168.1.3', [rule('egress', null)]), address('y', 'a', '192.168.1.4', [rule('ingress', '192.168.1.0/24')])] as const;
}

describe('tarsus-topology-workbench', () => {
	const surfaces = { wide: { w: 1180, h: 640 }, narrow: { w: 370, h: 480 } };
	const cases = [
		{ label: '20 instances / 7 networks, one project', spec: { projects: 1, networks: 7, instances: 20, admin: false } },
		{ label: '20 instances / 7 networks, administrator', spec: { projects: 3, networks: 7, instances: 20, admin: true } },
		{ label: '100 instances / 20 networks, administrator', spec: { projects: 8, networks: 20, instances: 100, admin: true } },
	];
	function behindCard(route: Route, boxes: Map<string, Box>) {
		return route.points.slice(1).some((b, i) => {
			const a = route.points[i];
			const line = { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
			return [...boxes.values()].some(box => overlaps(line, box));
		});
	}
	it.each(cases.flatMap(c => (['wide', 'narrow'] as const).map(size => ({ ...c, size }))))('shows every device without overlap: $label, $size', ({ spec, size }) => {
		const data = sampleTopology(spec), model = buildWorkbench(data, { project: data.instances[0].project_id, projectName: 'Mine' });
		const { boxes, frames } = layout(model, surfaces[size]);
		expect(boxes.size).toBe(data.networks.length + data.routers.length + data.instances.length);
		const all = [...boxes.values()];
		for (const [i, a] of all.entries()) for (const b of all.slice(i + 1)) expect(overlaps(a, b, 19)).toBe(false);
		const outlines = frames.map(f => ({ f, box: frameBox(f, boxes)! }));
		for (const { f, box } of outlines) {
			for (const [key, card] of boxes) expect(overlaps(card, f.members.includes(key) ? { ...box, h: FRAME_TITLE } : box)).toBe(false);
			for (const other of outlines) if (other.f !== f && other.f.kind === f.kind) expect(overlaps(box, other.box)).toBe(false);
		}
		const links = linksOf(model), routes = routeLinks(boxes, links);
		expect(routes).toHaveLength(links.length);
		expect(sharedLanes(routes)).toBe(0);
		for (const route of routes) expect(behindCard(route, boxes)).toBe(false);
		expect(crossings(routes)).toBeLessThan(links.length / 3);
	});
	it('puts tiers in order: external, router, switch, instances', () => {
		const data = sampleTopology(cases[0].spec), model = buildWorkbench(data);
		const { boxes } = layout(model, surfaces.wide);
		const top = (key: string) => boxes.get(key)!.y;
		for (const r of data.routers) {
			expect(top(`network:${data.networks[0].id}`)).toBeLessThan(top(`router:${r.id}`));
			for (const c of model.byDevice.get(`router:${r.id}`)!) if (c.network !== r.external_gateway_network_id) expect(top(`router:${r.id}`)).toBeLessThan(top(`network:${c.network}`));
		}
	});
	it('keeps dragged positions and moves automatic cards out from under them', () => {
		const model = buildWorkbench(sampleTopology(cases[0].spec)), { boxes } = layout(model, surfaces.wide);
		const [moved, covered] = cardsOf(model).filter(n => n.kind === 'instance').map(n => n.key);
		const { x, y } = boxes.get(covered)!;
		const placed = place(boxes, { [moved]: { x, y } });
		expect(placed.get(moved)).toMatchObject({ x, y });
		const all = [...placed.values()];
		for (const [i, a] of all.entries()) for (const b of all.slice(i + 1)) expect(overlaps(a, b)).toBe(false);
	});
	it('names owners from the response, also for projects without a network', () => {
		const data = topology();
		data.instances = [{ id: 'vm', name: 'vm', status: 'ACTIVE', project_id: 'q', network_names: [], ip_addresses: [] }];
		expect(buildWorkbench(data).owners.get('q')).toBeUndefined();
		data.owners = [{ project_id: 'q', project_name: 'Robotics', domain_id: 'd2', domain_name: 'Research', owner_status: 'known' }];
		expect(buildWorkbench(data).owners.get('q')).toMatchObject({ name: 'Robotics', domainName: 'Research' });
	});
	it('names the signed-in project and leaves a foreign shared network unnamed', () => {
		const data = topology();
		data.networks = data.networks.map(({ domain_id: _domain, ...n }) => n);
		data.networks.push({ ...data.networks[0], id: 'ext', is_external: true, project_id: 'other', subnet_details: [] });
		const model = buildWorkbench(data, { project: 'p', projectName: 'Mine', domain: 'd', domainName: 'Research' });
		expect(model.owners.get('p')).toMatchObject({ name: 'Mine', domainName: 'Research' });
		expect(model.owners.has('other')).toBe(false);
		expect(layout(model, surfaces.wide).frames.map(f => f.key)).toEqual(['project:p']);
	});
	it('writes link addresses into the neighbours and docks load balancers on their switch', () => {
		const data = sampleTopology(cases[0].spec), model = buildWorkbench(data), lb = data.load_balancers![0];
		const vm = data.instances[0], ip = vm.ip_addresses[0];
		expect(focusOf(model, `instance:${vm.id}`)?.notes.get(`network:${ip.network_id}`)).toEqual([ip.addr]);
		expect(focusOf(model, `network:${ip.network_id}`)?.notes.get(`instance:${vm.id}`)).toEqual([ip.addr]);
		expect(cardsOf(model).some(n => n.kind === 'lb')).toBe(false);
		expect(model.balancers.get(lb.vip_network_id!)).toContain(`lb:${lb.id}`);
		expect([...focusOf(model, `lb:${lb.id}`)!.notes.keys()]).toEqual(expect.arrayContaining(lb.members.map(m => `instance:${m.server_id}`)));
		expect(model.nodes.get(`instance:${vm.id}`)?.floating).toEqual([data.floating_ips[0].floating_ip_address]);
	});
	it('searches names, addresses and floating addresses', () => {
		const data = sampleTopology(cases[0].spec), model = buildWorkbench(data);
		const find = (q: string) => search(model, q, n => n.name).map(n => n.key);
		expect(find(data.instances[2].name.toUpperCase())).toEqual([`instance:${data.instances[2].id}`]);
		expect(find(data.instances[2].ip_addresses[0].addr)).toContain(`instance:${data.instances[2].id}`);
		expect(find(data.floating_ips[0].floating_ip_address)).toContain(`instance:${data.floating_ips[0].instance_id}`);
		expect(find(' ')).toEqual([]);
	});
	it('requires both directional policies and checks port ranges', () => {
		const [a, b] = pair();
		expect(checkConnectivity(topology(), a, b, 'tcp', 443)).toEqual({ path: 'local', egress: 'allow', ingress: 'allow', verdict: 'allow' });
		expect(checkConnectivity(topology(), a, b, 'tcp', 22).verdict).toBe('blocked');
		expect(checkConnectivity(topology(), b, a, 'tcp', 443).verdict).toBe('blocked');
	});
	it('distinguishes missing evidence from blocked ports', () => {
		const [a, b] = pair();
		b.groups = [];
		expect(checkConnectivity(topology(), a, b, 'tcp', 443).verdict).toBe('unknown');
		b.port.admin_state_up = false;
		expect(checkConnectivity(topology(), a, b, 'tcp', 443).verdict).toBe('blocked');
		expect(checkConnectivity(topology(), a, b, 'tcp', 0).verdict).toBe('unknown');
	});
	it('requires visible gateway adjacency for an inter-subnet inference', () => {
		const data = topology();
		const [a] = pair();
		const b = address('y', 'b', '192.168.2.4', [rule('ingress', null)]);
		expect(checkConnectivity(data, a, b, 'tcp', 443).verdict).toBe('unknown');
		data.routers = [{ id: 'r', name: 'r', status: 'ACTIVE', external_gateway_network_id: null, external_gateway_ips: [], project_id: 'p', is_distributed: false, is_ha: false, connected_subnet_ids: ['s-a', 's-b'], dvr_subnet_ids: [], interface_ips: [{ ip_address: '192.168.1.1', subnet_id: 's-a' }, { ip_address: '192.168.2.1', subnet_id: 's-b' }] }];
		expect(checkConnectivity(data, a, b, 'tcp', 443)).toMatchObject({ path: 'router', verdict: 'allow' });
	});
});
