import { describe, expect, it } from 'vitest';
import type { TopologyData, TopologyNetwork } from '$lib/types/topology';
import type { SecurityGroupRule } from '$lib/types/securityGroup';
import { checkConnectivity, type Endpoint } from './connectivity';
import { buildWorkbench, scene, PAGE_SIZE, cablePath, bestColumns } from './model';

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
	it('bounds an expanded 560-device network and collapses it into a single switch card', () => {
		const data = topology();
		data.instances = Array.from({ length: 560 }, (_, i) => ({ id: `vm-${i}`, name: `VM ${i}`, status: 'ACTIVE', project_id: 'p', network_names: ['a'], ip_addresses: [
			{ addr: `192.168.1.${i}`, type: 'fixed', network_name: 'a', network_id: 'a', port_id: `port-${i}` },
			{ addr: `10.10.1.${i}`, type: 'fixed', network_name: 'a', network_id: 'a', port_id: `port-${i}` },
		] }));
		const model = buildWorkbench(data);
		expect(scene(model, '', 0).keys).toEqual(['domain:d']);
		expect(scene(model, 'project:p', 0).keys).toEqual(['network:a', 'network:b']);
		expect(scene(model, 'project:p', 0).cables).toEqual([]);
		expect(scene(model, 'network:a', 0)).toMatchObject({ count: 560, pages: Math.ceil(560 / PAGE_SIZE) });
		expect(scene(model, 'network:a', 0).cables).toHaveLength(PAGE_SIZE);
		expect(scene(model, 'network:a', 99).keys).toContain('instance:vm-559');
	});
	it('does not infer device ownership from a shared network', () => {
		const data = topology();
		data.instances = [{ id: 'vm', name: 'vm', status: 'ACTIVE', project_id: 'orphan', network_names: ['a'], ip_addresses: [{ addr: '192.168.1.2', type: 'fixed', network_name: 'a', network_id: 'a' }] }];
		const m = buildWorkbench(data);
		expect(m.parent.get('project:orphan')).toBe('domain:');
		expect(m.links.get('a')?.[0].node).toBe('instance:vm');
		expect(cablePath({ x: 10, y: 20 }, { x: 90, y: 100 }, 0)).toBe('M 10 20 V 82 H 90 V 100');
	});
	it('chooses columns for the surface and routes lower rows through the gap', () => {
		expect(bestColumns(6, true, 372, 420)).toBeLessThan(3);
		expect(bestColumns(12, true, 1270, 765)).toBeGreaterThan(3);
		expect(bestColumns(0, false, 0, 0)).toBe(3);
		expect(cablePath({ x: 100, y: 96 }, { x: 400, y: 300 }, 0, 280)).toBe('M 100 96 V 108 H 280 V 282 H 400 V 300');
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
