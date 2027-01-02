import { beforeEach, describe, expect, it } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t as tp } from '$lib/i18n/ns/physical-ports';
import { hostAdjacency, switchAdjacency } from '../adjacency';
import { buildRadialGraph, edgeRate } from '../radialGraph';
import { edgeLabel, stateLabel } from '../presentation';
import { makeCable as cable, makeCabledSnapshot, makeOverview } from './fixtures';

const HOST = 'compute:node-a';
beforeEach(() => initLocale('ko'));

describe('operator-declared cables on the infrastructure map', () => {
	it('draws a declared cable from its declaration only: no rate, no direction, own state', () => {
		const graph = buildRadialGraph(makeCabledSnapshot(), true, makeOverview());
		const declared = graph.edges.find(edge => edge.id === 'physical:declared:d1')!;
		expect(declared).toMatchObject({ layer: 'physical', evidence: 'operator_declared', state: 'declared', source: `host:${HOST}`, lane: 0 });
		expect(graph.nodes.find(node => node.id === declared.target)).toMatchObject({ kind: 'port', label: 'Ethernet9', deviceId: 'switch:sw-b' });
		expect(declared.port).toBeUndefined(); expect(declared.link).toBeUndefined();
		expect(edgeRate(declared, 'pps')).toBeNull(); expect(edgeRate(declared, 'Bps')).toBeNull();
		expect(declared.ends).toEqual({ source: { label: 'eno2', speedMbps: 10_000 }, target: { label: 'Ethernet9', speedMbps: null } });
		expect(edgeLabel(declared, graph, 'pps')).toContain(`${tp('cable.declared')} · eno2 ↔ Ethernet9`);
		expect(stateLabel('declared')).toBe(tp('cable.declared'));
	});
	it('adds a switch that only a declaration names, marked declared, on the switch ring', () => {
		const snapshot = makeCabledSnapshot(), graph = buildRadialGraph(snapshot, true, makeOverview());
		const node = graph.nodes.find(item => item.id === 'switch:declared:mgmt-edge')!;
		expect(node).toMatchObject({ kind: 'switch', label: 'mgmt-edge', state: 'declared', declared: true });
		expect(Math.hypot(node.x, node.y)).toBeCloseTo(graph.switchRadius, 5);
		expect(graph.nodes.filter(item => item.kind === 'switch')).toHaveLength(3);
		expect(graph.edges.find(edge => edge.id === 'physical:declared:d2')).toMatchObject({ source: 'host:storage:node-c', state: 'declared' });
		// Without the overview nothing declared exists; polled switches keep their observed state.
		const plain = buildRadialGraph(snapshot, true);
		expect(plain.nodes.filter(item => item.kind === 'switch')).toHaveLength(2);
		expect(plain.edges.some(edge => edge.evidence === 'operator_declared')).toBe(false);
	});
	it('never invents a cable: unknown hosts and unevidenced NICs get no edge', () => {
		const graph = buildRadialGraph(makeCabledSnapshot(), true, makeOverview());
		expect(graph.edges.some(edge => edge.id === 'physical:declared:ghost')).toBe(false);
		const cabled = graph.edges.filter(edge => edge.evidence && (edge.source === `host:${HOST}` || edge.target === `host:${HOST}`));
		expect(cabled.flatMap(edge => [edge.ends!.source.label, edge.ends!.target.label]).filter(label => label.startsWith('eno')).sort()).toEqual(['eno1', 'eno1', 'eno2']);
	});
	it('keeps a declaration declared when the observation snapshot is unverified', () => {
		const graph = buildRadialGraph(makeCabledSnapshot(), false, makeOverview());
		expect(graph.edges.find(edge => edge.id === 'physical:declared:d1')!.state).toBe('declared');
		expect(graph.edges.filter(edge => edge.link).every(edge => edge.state === 'stale')).toBe(true);
	});
	it('flags a declaration that disagrees with LLDP on both cables instead of merging them', () => {
		const overview = makeOverview([cable({ id: 'declared:d3', declared_link_id: 'd3', host_interface: 'eno1', switch_id: 'switch:sw-a', switch_port: 'Ethernet6', switch_port_id: 'switch:sw-a:if:6', conflict: true })]);
		overview.cables[0].conflict = true;
		const graph = buildRadialGraph(makeCabledSnapshot(), true, overview);
		expect(graph.edges.find(edge => edge.id === 'physical:declared:d3')).toMatchObject({ state: 'conflict', conflict: true, target: 'port:switch:sw-a:if:6' });
		const lldp = graph.edges.filter(edge => edge.link?.id === 'fabric-link:0');
		expect(lldp).toHaveLength(2); expect(lldp.every(edge => edge.conflict === true && edge.evidence === 'lldp')).toBe(true);
		expect(edgeLabel(lldp[0], graph, 'pps')).toContain(tp('cable.conflict'));
	});
	it('labels each drawn cable end with the port that is actually at that end', () => {
		const graph = buildRadialGraph(makeCabledSnapshot(), true);
		const rx = graph.edges.find(edge => edge.id === 'physical:fabric-link:0:rx')!, tx = graph.edges.find(edge => edge.id === 'physical:fabric-link:0:tx')!;
		expect(rx).toMatchObject({ source: `host:${HOST}`, target: 'port:switch:sw-a:if:5' });
		expect([rx.ends!.source.label, rx.ends!.target.label]).toEqual(['eno1', 'Ethernet5']);
		// The TX edge starts at the switch port, so the switch port name leads.
		expect(tx).toMatchObject({ source: 'port:switch:sw-a:if:5', target: `host:${HOST}` });
		expect([tx.ends!.source.label, tx.ends!.target.label]).toEqual(['Ethernet5', 'eno1']);
	});
});

describe('per-port cable adjacency', () => {
	it('lists every physical NIC with its evidenced peers and leaves the rest unknown', () => {
		const rows = hostAdjacency(makeCabledSnapshot(), makeOverview(), HOST);
		expect(rows.map(row => row.nic.name)).toEqual(['eno1', 'eno2', 'eno3']);
		expect(rows[0].peers).toEqual([expect.objectContaining({ evidence: 'lldp', tone: 'verified', kind: 'switch', owner: 'switch-a', port: 'Ethernet5', operstate: 'up', nodeId: 'switch:switch:sw-a' })]);
		expect(rows[1].peers).toEqual([expect.objectContaining({ evidence: 'operator_declared', tone: 'declared', owner: 'switch-b', port: 'Ethernet9', vlans: '100-110', operstate: null })]);
		expect(rows[2].peers).toEqual([]);
	});
	it('shows LLDP only when the declaration read is unavailable and marks unverified LLDP stale', () => {
		const snapshot = makeCabledSnapshot();
		expect(hostAdjacency(snapshot, null, HOST).map(row => row.peers.length)).toEqual([1, 0, 0]);
		const stale = hostAdjacency(snapshot, makeOverview(), HOST, false);
		expect(stale[0].peers[0].tone).toBe('unknown'); expect(stale[1].peers[0].tone).toBe('declared');
	});
	it('lists switch ports with host NICs, switch uplinks and declared ports the collector never polled', () => {
		const snapshot = makeCabledSnapshot();
		snapshot.fabric.links.push({ id: 'trunk', source: { kind: 'switch', id: 'switch:sw-a', port: 'Ethernet6' }, target: { kind: 'switch', id: 'switch:sw-b', port: 'Ethernet8' }, source_port_id: 'switch:sw-a:if:6', target_port_id: 'switch:sw-b:if:8', captured_at: 1_800_000_000, state: 'fresh', evidence: 'lldp' });
		const a = switchAdjacency(snapshot, makeOverview(), 'switch:sw-a');
		expect(a.map(row => row.name)).toEqual(['Ethernet5', 'Ethernet6']);
		expect(a[0].peers).toEqual([expect.objectContaining({ kind: 'host', owner: 'node-a', port: 'eno1', evidence: 'lldp' })]);
		expect(a[1].peers.map(peer => `${peer.kind}:${peer.owner}:${peer.port}`).sort()).toEqual(['host:node-b:eno1', 'switch:switch-b:Ethernet8']);
		const b = switchAdjacency(snapshot, makeOverview(), 'switch:sw-b');
		expect(b.map(row => [row.key, row.port === null])).toEqual([['switch:sw-b:if:8', false], ['name:Ethernet9', true], ['name:Ethernet10', true]]);
		expect(b[1].peers).toEqual([expect.objectContaining({ kind: 'host', owner: 'node-a', port: 'eno2', evidence: 'operator_declared', speedMbps: 10_000 })]);
		// A declaration for a host outside the inventory stays listed under the id the operator gave.
		expect(b[2].peers).toEqual([expect.objectContaining({ kind: 'host', owner: 'compute:not-in-inventory', port: 'eno2', speedMbps: null, operstate: null })]);
		const declaredOnly = switchAdjacency(snapshot, makeOverview(), 'declared:mgmt-edge');
		expect(declaredOnly).toEqual([expect.objectContaining({ key: 'name:Gi0/7', port: null, peers: [expect.objectContaining({ owner: 'node-c', port: 'eno9' })] })]);
	});
});
