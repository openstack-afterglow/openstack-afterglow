import { describe, expect, it } from 'vitest';
import { beforeEach } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/physical-ports';
import { bitRate, cableTone, connector, jackState, orthogonalPath, parseVlanId, shortPortLabel, speedLabel, speedTier, verticalPath, vlanCarriage, vlanContains, vlanLabel, vlanRanges } from '../ports';
import { vlanBadge, vlanShort, vlanSummary } from '../vlanText';
import { evidence, portVlan } from './fixtures';
import { buildPathModel, switchHref } from '../pathModel';
import { instancePath } from './fixtures';

describe('port presentation helpers', () => {
	it('maps speed, state and connector without inventing values', () => {
		expect([speedTier(10_000), speedTier(1_000), speedTier(2_500), speedTier(null), speedTier(0)]).toEqual(['10g', '1g', '1g', 'unknown', 'unknown']);
		expect([speedLabel(10_000), speedLabel(2_500), speedLabel(100), speedLabel(null)]).toEqual(['10G', '2.5G', '100M', null]);
		expect([connector(10_000), connector(1_000)]).toEqual(['sfp', 'rj45']);
		expect([jackState('UP'), jackState('down'), jackState(undefined), jackState('dormant')]).toEqual(['up', 'down', 'unknown', 'unknown']);
		expect(bitRate(450_000)).toBe('3.6 Mbps');
		expect(bitRate(null)).toBeNull();
		expect(shortPortLabel('Te1/0/48')).toBe('48');
		expect(shortPortLabel('eno1')).toBe('eno1');
		expect(vlanRanges('100,200-210')).toEqual([{ from: 100, to: 100 }, { from: 200, to: 210 }]);
	});

	it('ranks cable tone by evidence and keeps conflicts visible', () => {
		expect(cableTone('lldp', 'fresh')).toBe('verified');
		expect(cableTone('operator_declared', 'declared')).toBe('declared');
		expect(cableTone('lldp', 'fresh', true)).toBe('conflict');
		expect(cableTone('lldp', 'down')).toBe('down');
		expect(cableTone(null, null)).toBe('unknown');
	});

	it('routes cables orthogonally in both orientations', () => {
		expect(orthogonalPath(0, 10, 100, 10)).toBe('M 0 10 H 100');
		expect(orthogonalPath(0, 0, 100, 50)).toMatch(/^M 0 0 H 44 Q 50 0 50 6 V 44 Q 50 50 56 50 H 100$/);
		expect(verticalPath(10, 0, 10, 80)).toBe('M 10 0 V 80');
		expect(verticalPath(0, 0, 60, 100)).toContain('H 54');
	});
});

describe('physical path model', () => {
	it('places vNICs on hosts, cables on exact switch ports and leaves unknown peers uncabled', () => {
		const model = buildPathModel(instancePath());
		const host = model.hosts[0];
		expect(host.bridges).toEqual(['br-int', 'br-provider', 'bond0']);
		expect(host.nics.map((row) => [row.nic.name, row.carries, row.cables.map((cable) => cable.tone)])).toEqual([
			['eth0', 'bridge_mac', ['verified']],
			['eth1', 'declared', ['declared']],
			['eth3', null, []],
		]);
		expect(model.segments.filter((segment) => segment.tone !== 'virtual').map((segment) => [segment.from, segment.to, segment.animated])).toEqual([
			['nic:compute:cmp-1:eth0', 'sw:switch:core1:Te1/0/1', true],
			['nic:compute:cmp-1:eth1', 'sw:switch:core1:Te1/0/2', false],
		]);
		// vNIC → carrying NICs only; never a virtual link to the uncabled, non-carrying eth3.
		expect(model.segments.filter((segment) => segment.tone === 'virtual').map((segment) => segment.to)).toEqual(['nic:compute:cmp-1:eth0', 'nic:compute:cmp-1:eth1']);
	});

	it('keeps unbound and unobserved vNICs out of host cards', () => {
		const path = instancePath();
		path.vnics.push({ ...path.vnics[0], port_id: 'port-unbound', host_id: null, binding_host: null, uplinks: [] });
		const model = buildPathModel(path);
		expect(model.unplaced.map((vnic) => vnic.port_id)).toEqual(['port-unbound']);
	});

	it('links only polled switches to the switch detail page', () => {
		expect(switchHref('switch:core1')).toBe('/admin/infrastructure-topology/switches/switch%3Acore1');
		expect(switchHref('declared:Rack A')).toBeNull();
	});
});

describe('port VLAN presentation', () => {
	beforeEach(() => initLocale('ko'));
	const access = portVlan({ mode: 'access', access_vlan: 20, pvid: 20, untagged_vlans: '20' });
	const trunk = portVlan({ mode: 'trunk', native_vlan: 1, pvid: 1, untagged_vlans: '1', tagged_vlans: '20,100-110' });
	const pvidOnly = portVlan({ pvid: 30, source: 'lldp', basis: 'lldp_host' });

	it('labels access, trunk and PVID-only ports without presenting a PVID as an access VLAN', () => {
		expect(vlanLabel(access)).toEqual({ kind: 'access', id: 20 });
		expect(vlanLabel(trunk)).toEqual({ kind: 'trunk', id: 1 });
		expect(vlanLabel(pvidOnly)).toEqual({ kind: 'pvid', id: 30 });
		expect([vlanShort(access), vlanShort(trunk), vlanShort(pvidOnly)]).toEqual(['VLAN 20', t('vlan.mode.trunk'), 'PVID 30']);
		expect([vlanBadge(access), vlanBadge(trunk), vlanBadge(portVlan({ mode: 'hybrid' })), vlanBadge(pvidOnly)]).toEqual(['20', 'T', 'H', 'P30']);
	});

	it('never produces a label or badge for a port that was not collected', () => {
		expect([vlanLabel(null), vlanLabel(undefined), vlanShort(null), vlanBadge(undefined)]).toEqual([null, null, null, null]);
		expect(vlanSummary(null)).toBe(t('vlan.notCollected'));
		// A member list without mode or PVID (a declared cable note) has no short label either.
		expect(vlanLabel(portVlan({ member_vlans: '100-110', source: 'declared', basis: 'declared_cable' }))).toBeNull();
	});

	it('summarises each evidence row and finds how a port carries one VLAN', () => {
		expect(vlanSummary(access)).toBe(t('vlan.accessValue', { vlan: '20' }));
		expect(vlanSummary(trunk)).toBe([t('vlan.mode.trunk'), t('vlan.nativeValue', { vlan: '1' }), t('vlan.taggedValue', { vlans: '20,100-110' }), t('vlan.untaggedValue', { vlans: '1' })].join(' · '));
		expect(vlanSummary(evidence({ pvid: 7, basis: 'lldp_host', source: 'lldp', member_vlans: '7,30', complete: false }))).toBe(`PVID 7 · ${t('vlan.memberValue', { vlans: '7,30' })}`);
		expect([vlanCarriage(trunk, 1), vlanCarriage(trunk, 105), vlanCarriage(trunk, 300), vlanCarriage(pvidOnly, 30), vlanCarriage(null, 1)]).toEqual(['untagged', 'tagged', null, 'pvid', null]);
		expect(vlanCarriage(portVlan({ member_vlans: '40-50' }), 45)).toBe('member');
		expect([vlanContains('1,100-110', 110), vlanContains('1,100-110', 111), vlanContains(null, 1)]).toEqual([true, false, false]);
		expect([parseVlanId(' 20 '), parseVlanId('4094'), parseVlanId('0'), parseVlanId('4095'), parseVlanId('2x'), parseVlanId('')]).toEqual([20, 4094, null, null, null, null]);
	});
});
