import type { TopologyData, TopologyInstance, TopologyNetwork, TopologyTraffic, TopologyTrafficHistory, TrafficRate } from '$lib/types/topology';

/** Synthetic topologies with the production response shape. Used by tests and browser evidence only. */
const uuid = (kind: string, n: number) => `${kind}${n.toString(16).padStart(8 - kind.length, '0')}-0000-4000-8000-000000000000`;

interface Spec { projects: number; networks: number; instances: number; admin: boolean }

export function sampleTopology({ projects, networks, instances, admin }: Spec): TopologyData {
	const domain = (p: number) => p % 2;
	const owner = (p: number) => ({ project_id: uuid('a', p), project_name: ['AI Lab', 'Web Platform', 'Data Engineering', 'Course 2026', 'Robotics'][p % 5] + (p > 4 ? ` ${p}` : ''),
		domain_id: uuid('d', domain(p)), domain_name: ['Research', 'Teaching'][domain(p)], owner_status: 'known' as const });
	const net = (n: number, name: string, project: number, cidr: string, extra: Partial<TopologyNetwork> = {}): TopologyNetwork => ({
		id: uuid('b', n), name, status: 'ACTIVE', is_external: false, is_shared: false,
		...(admin ? owner(project) : { project_id: uuid('a', project) }),
		subnet_details: [{ id: uuid('c', n), name: `${name}-subnet`, cidr, ip_version: 4, gateway_ip: cidr.replace('0/24', '1'), dhcp_enabled: true }], ...extra,
	});
	const nets = [
		net(0, 'public', 99, '203.0.113.0/24', { is_external: true, project_name: admin ? 'admin' : undefined, domain_name: admin ? 'Default' : undefined, domain_id: admin ? uuid('d', 9) : undefined }),
		net(1, 'shared-storage', 99, '10.250.0.0/24', { is_shared: true, project_name: admin ? 'admin' : undefined, domain_name: admin ? 'Default' : undefined, domain_id: admin ? uuid('d', 9) : undefined }),
	];
	const names = ['service', 'k3s-cluster-production', 'database', 'lab', 'staging'];
	for (let n = 2; n < networks; n++) nets.push(net(n, `${names[(n - 2) % 5]}-net${n > 6 ? `-${n}` : ''}`, (n - 2) % projects, `10.10.${n * 10 % 250}.0/24`));
	const privateNets = nets.slice(2);
	const address = (network: TopologyNetwork, vm: number, slot: number) => ({
		addr: network.subnet_details[0].cidr.replace('0/24', String(20 + vm)), type: 'fixed', network_name: network.name, network_id: network.id,
		port_id: `${uuid('e', vm * 4 + slot)}`, mac_addr: `fa:16:3e:00:${(vm >> 4).toString(16).padStart(2, '0')}:${(vm % 16).toString(16)}${slot}`,
	});
	const vms: TopologyInstance[] = [];
	for (let i = 0; i < instances; i++) {
		// Half of the instances share the first switch, like the 11-port network in production.
		const home = i < Math.min(11, instances / 2) ? privateNets[0] : privateNets[i % privateNets.length];
		const attached = [home];
		const project = privateNets.indexOf(home) % projects;
		const sibling = privateNets.find((n, at) => n !== home && at % projects === project);
		if (i % 7 === 3 && sibling) attached.push(sibling);
		if (i % 9 === 5) attached.push(nets[1]);
		const base = ['k3s-cluster-production-worker', 'web-frontend', 'gpu-training-node-a100', 'jupyter', 'ci-runner'][i % 5];
		vms.push({ id: uuid('f', i), name: `${base}-${i}`, status: i % 8 === 6 ? 'SHUTOFF' : i === 13 ? 'ERROR' : 'ACTIVE', project_id: uuid('a', project),
			network_names: attached.map(n => n.name), is_database: home.name.startsWith('database') && i % 2 === 0, flavor_name: 'm1.large',
			ip_addresses: attached.map((n, slot) => address(n, i, slot)) });
	}
	// One instance sits directly on the external network and one has no interface at all.
	if (instances > 6) {
		vms[instances - 1].ip_addresses = [address(nets[0], instances - 1, 0)];
		vms[instances - 2].ip_addresses = [];
	}
	const routers = Array.from({ length: Math.min(projects + 1, privateNets.length) }, (_, r) => {
		const project = r % projects;
		const mine = privateNets.filter((_, at) => at % projects === project);
		const inside = r < projects ? mine.slice(0, Math.max(1, mine.length - 1)) : mine.slice(-1);
		return { id: uuid('9', r), name: `${['main', 'edge', 'lab', 'course', 'robot'][r % 5]}-router-${r}`, status: 'ACTIVE', external_gateway_network_id: nets[0].id, external_gateway_ips: [`203.0.113.${10 + r}`],
			interface_ips: inside.map(n => ({ ip_address: n.subnet_details[0].gateway_ip!, subnet_id: n.subnet_details[0].id })),
			is_distributed: false, is_ha: true, connected_subnet_ids: [], dvr_subnet_ids: [], project_id: uuid('a', project), enable_snat: true };
	});
	const routed = new Set(routers.flatMap(r => r.interface_ips.map(ip => ip.subnet_id)));
	const reachable = (vm: TopologyInstance) => nets.some(n => n.id === vm.ip_addresses[0]?.network_id && routed.has(n.subnet_details[0].id));
	const floating_ips: TopologyData['floating_ips'] = vms.filter((vm, i) => i % 4 === 0 && reachable(vm)).map((vm, i) => ({
		id: uuid('8', i), floating_ip_address: `203.0.113.${100 + i}`, fixed_ip_address: vm.ip_addresses[0].addr, status: 'ACTIVE', port_id: vm.ip_addresses[0].port_id!,
		floating_network_id: nets[0].id, project_id: vm.project_id!, instance_id: vm.id, instance_name: vm.name,
	}));
	const load_balancers = Array.from({ length: Math.max(2, Math.floor(instances / 20)) }, (_, i) => {
		const n = privateNets[(i ? i : 0) % privateNets.length];
		return { id: uuid('7', i), name: `kube_service_production_ingress-${i}`, vip_address: n.subnet_details[0].cidr.replace('0/24', '250'), vip_port_id: uuid('6', i), vip_subnet_id: n.subnet_details[0].id,
			vip_network_id: n.id, provisioning_status: 'ACTIVE', operating_status: i ? 'DEGRADED' : 'ONLINE', project_id: n.project_id, listeners: [],
			members: vms.filter(vm => vm.ip_addresses[0]?.network_id === n.id).slice(0, 3).map((vm, m) => ({ id: `${i}-${m}`, address: vm.ip_addresses[0].addr, protocol_port: 443, status: 'ONLINE', subnet_id: n.subnet_details[0].id, pool_id: `pool-${i}`, server_id: vm.id })) };
	});
	// One address on a load balancer, and some that nobody uses.
	const web = load_balancers.find(lb => routed.has(lb.vip_subnet_id));
	if (web) floating_ips.push({ id: uuid('8', 90), floating_ip_address: '203.0.113.200', fixed_ip_address: web.vip_address, status: 'ACTIVE', port_id: web.vip_port_id, floating_network_id: nets[0].id, project_id: web.project_id, instance_id: null, instance_name: null });
	for (let i = 0; i < Math.max(2, Math.floor(instances / 12)); i++) floating_ips.push({ id: uuid('8', 100 + i), floating_ip_address: `203.0.113.${220 + i}`, fixed_ip_address: null, status: 'DOWN', port_id: null, floating_network_id: nets[0].id, project_id: uuid('a', i % projects), instance_id: null, instance_name: null });
	const data: TopologyData = { networks: nets, routers, instances: vms, floating_ips, load_balancers };
	if (admin) data.owners = [...Array.from({ length: projects }, (_, p) => owner(p)), { ...owner(99), project_name: 'admin', domain_id: uuid('d', 9), domain_name: 'Default' }];
	return data;
}

/**
 * Rates in the shape of `GET /networks/topology/traffic`: per NIC where libvirt reports it, only a
 * total for some instances, nothing for others, and never a router. `tick` moves the values a little.
 */
export function sampleTraffic(data: TopologyData, ts = 1_798_600_000, tick = 0): TopologyTraffic {
	const traffic: TopologyTraffic = { ts, instances: {}, networks: {}, routers: {}, load_balancers: {}, interfaces: {}, _meta: { router_traffic: 'exporter_required' } };
	const add = (to: Record<string, TrafficRate>, id: string, r: TrafficRate) => { to[id] = { rx_bps: (to[id]?.rx_bps ?? 0) + r.rx_bps, tx_bps: (to[id]?.tx_bps ?? 0) + r.tx_bps }; };
	data.instances.forEach((vm, i) => {
		if (vm.status !== 'ACTIVE' || i % 11 === 7) return;
		const perPort = i % 9 !== 4;
		vm.ip_addresses.forEach((ip, slot) => {
			const size = [3e2, 8e3, 6e4, 9e5, 7e6, 4.2e7, 3.1e8][(i * 3 + slot) % 7] * (1 + .25 * Math.sin(tick / 2 + i));
			const rate = i % 3 ? { rx_bps: size, tx_bps: size / 6 } : { rx_bps: size / 8, tx_bps: size };
			add(traffic.instances, vm.id, rate);
			if (perPort) traffic.interfaces![ip.port_id!] = { instance_id: vm.id, network_id: ip.network_id!, mac_address: ip.mac_addr!, ...rate };
			if (perPort || vm.ip_addresses.length === 1) add(traffic.networks, ip.network_id!, rate);
		});
	});
	for (const [i, lb] of (data.load_balancers ?? []).entries()) traffic.load_balancers[lb.id] = { rx_bps: 2.4e6 * (i + 1), tx_bps: 3e5 };
	return traffic;
}
export function sampleHistory(data: TopologyData, network: string, ts = 1_798_600_000): TopologyTrafficHistory {
	const series = Array.from({ length: 60 }, (_, i) => ({ ts: ts - (59 - i) * 15, ...(sampleTraffic(data, ts, i - 59).networks[network] ?? { rx_bps: 0, tx_bps: 0 }) }));
	return { network_id: network, range: '15m', step_s: 15, window: '2m', series, stats: { avg: null, max: null, latest: series.at(-1)! } };
}
