import { describe, expect, it } from 'vitest';
import type { TrafficRate } from '$lib/types/topology';
import { sampleTopology, sampleTraffic } from './fixtures';
import { buildWorkbench, focusOf, linkKey } from './model';
import { bitrate, buildLoads, levelOf, remember, segments, seriesOf, widthOf } from './traffic';

const data = sampleTopology({ projects: 1, networks: 7, instances: 20, admin: false }), model = buildWorkbench(data);
const rate = (rx_bps: number, tx_bps: number): TrafficRate => ({ rx_bps, tx_bps });
const empty = { ts: 1, instances: {}, networks: {}, routers: {}, load_balancers: {} };

describe('@pure:topology-workbench traffic', () => {
	it('has no loads without measurements', () => {
		expect(buildLoads(model, null)).toBeNull();
		expect(buildLoads(model, empty)).toBeNull();
	});
	it('uses the NIC rate, falls back to the total only for a single NIC, and never fills in routers', () => {
		const single = data.instances.find(i => i.ip_addresses.length === 1)!, multi = data.instances.find(i => i.ip_addresses.length > 1)!;
		const link = (vm: typeof single) => linkKey(model.byDevice.get(`instance:${vm.id}`)![0]);
		const loads = buildLoads(model, { ...empty, instances: { [single.id]: rate(5, 7), [multi.id]: rate(9, 9) } })!;
		expect(loads.links.get(link(single))).toEqual(rate(5, 7));
		expect(loads.links.has(link(multi))).toBe(false);
		expect(loads.devices.get(`instance:${multi.id}`)).toEqual(rate(9, 9));
		const ip = multi.ip_addresses[1];
		const nic = buildLoads(model, { ...empty, interfaces: { [ip.port_id!]: { instance_id: multi.id, network_id: ip.network_id!, mac_address: '', ...rate(3, 4) } } })!;
		expect([...nic.links]).toEqual([[`instance:${multi.id}/${ip.network_id}`, { rx_bps: 3, tx_bps: 4 }]]);
		expect([...buildLoads(model, sampleTraffic(data))!.links.keys()].some(k => k.startsWith('router:'))).toBe(false);
	});
	it('sums a shared trunk and points the stronger way', () => {
		const a = { key: 'a', points: [{ x: 0, y: 0 }, { x: 0, y: 100 }, { x: 50, y: 100 }] }, b = { key: 'b', points: [{ x: 0, y: 0 }, { x: 0, y: 200 }] };
		const [trunk, toA, toB] = segments([a, b], new Map([['a', rate(100, 10)], ['b', rate(5, 50)]]));
		expect(trunk).toMatchObject({ d: 'M0 0L0 100', bps: 165, measured: true, arrow: { x: 0, y: 50, angle: 90 } });
		expect(toA.d).toBe('M0 100L50 100');
		expect(toB).toMatchObject({ d: 'M0 200L0 100', bps: 55 });
	});
	it('keeps a stretch without any measurement apart from a measured zero', () => {
		const line = { key: 'a', points: [{ x: 0, y: 0 }, { x: 80, y: 0 }] };
		expect(segments([line], new Map())[0]).toMatchObject({ measured: false });
		const [zero] = segments([line], new Map([['a', rate(0, 0)]]));
		expect(zero).toMatchObject({ measured: true, level: 0 });
		expect(zero.flow).toBeUndefined();
	});
	it('grows width and level with the rate and formats units', () => {
		expect([0, 1e4, 1e6, 1e8].map(levelOf)).toEqual([0, 1, 2, 3]);
		expect(widthOf(1e8)).toBeGreaterThan(widthOf(1e5));
		expect([0, 950, 1500, 42e6, 1.2e9].map(bitrate)).toEqual(['0 bps', '950 bps', '1.5 kbps', '42 Mbps', '1.2 Gbps']);
	});
	it('remembers fifteen minutes, ignores repeats and starts over after a gap', () => {
		let samples = remember([], { ...empty, ts: 1000, networks: { n: rate(1, 2) } });
		expect(remember(samples, { ...empty, ts: 1000 })).toBe(samples);
		for (let i = 1; i <= 70; i++) samples = remember(samples, { ...empty, ts: 1000 + i * 15 });
		expect(samples).toHaveLength(61);
		expect(seriesOf(samples, 'network:n')).toEqual([]);
		expect(remember(samples, { ...empty, ts: 5000 })).toHaveLength(1);
	});
});

describe('@pure:topology-workbench floating IPs', () => {
	it('finds the router by gateway and subnet and leaves an ambiguous path open', () => {
		const ip = data.floating_ips[0], key = `fip:${ip.id}`, path = model.floating.get(key)!;
		expect(path).toMatchObject({ external: `network:${data.networks[0].id}`, device: `instance:${ip.instance_id}` });
		expect(path.cables).toHaveLength(3);
		expect([...focusOf(model, key)!.notes.keys()]).toEqual(expect.arrayContaining([path.external, path.router, path.network, path.device]));
		const twin = { ...data.routers[0], id: 'twin' }, doubled = buildWorkbench({ ...data, routers: [...data.routers, twin] }).floating.get(key)!;
		expect(doubled.router).toBeUndefined();
		expect(doubled.cables).toHaveLength(1);
	});
	it('limits the chips on a card and counts the rest', () => {
		const free = Array.from({ length: 12 }, (_, i) => ({ ...data.floating_ips.at(-1)!, id: `free-${i}`, floating_ip_address: `203.0.113.${i + 1}` }));
		const many = buildWorkbench({ ...data, floating_ips: free }), external = `network:${data.networks[0].id}`;
		expect(many.docks.get(external)).toEqual({ keys: ['fip:free-0', 'fip:free-1', 'fip:free-2', 'fip:free-3'], more: 8 });
		expect(buildWorkbench({ ...data, floating_ips: free }, {}, false).docks.has(external)).toBe(false);
	});
	it('keeps an address whose network and device are not visible out of the picture', () => {
		const lost = buildWorkbench({ ...data, networks: data.networks.slice(1), floating_ips: [data.floating_ips.at(-1)!] });
		expect(lost.parent.has(`fip:${data.floating_ips.at(-1)!.id}`)).toBe(false);
		expect(lost.nodes.has(`fip:${data.floating_ips.at(-1)!.id}`)).toBe(true);
	});
});
