import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { auth } from '$lib/stores/auth';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/physical-ports';
import PhysicalPathSection from '../PhysicalPathSection.svelte';
import PortStrip from '../PortStrip.svelte';
import PortJack from '../PortJack.svelte';
import SwitchDetail from '../SwitchDetail.svelte';
import { instancePath, switchDetail } from './fixtures';

const api = vi.hoisted(() => ({ getPhysicalPath: vi.fn(), getPhysicalSwitch: vi.fn(), listPhysicalSwitches: vi.fn(), listDeclaredLinks: vi.fn(), createDeclaredLink: vi.fn(), deleteDeclaredLink: vi.fn(), createDeclaredPortVlan: vi.fn(), updateDeclaredPortVlan: vi.fn(), deleteDeclaredPortVlan: vi.fn() }));
const ui = vi.hoisted(() => ({ confirm: vi.fn(), success: vi.fn(), error: vi.fn() }));
vi.mock('$lib/api/physicalPaths', () => api);
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: ui.confirm }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: ui.success, error: ui.error } }));

beforeEach(() => {
	initLocale('ko');
	api.getPhysicalPath.mockReset().mockResolvedValue(instancePath());
	api.getPhysicalSwitch.mockReset().mockResolvedValue(switchDetail());
	for (const call of [api.createDeclaredPortVlan, api.updateDeclaredPortVlan, api.deleteDeclaredPortVlan]) call.mockReset().mockResolvedValue({});
	ui.confirm.mockReset().mockResolvedValue(true);
	ui.success.mockReset();
	ui.error.mockReset();
	auth.set({ ...get(auth), token: 'token-a', userId: 'user-a', projectId: 'project-a', isSystemAdmin: true });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.removeItem('afterglow.physicalPaths.open'); });

describe('PortJack', () => {
	it('states speed and link in text, not colour only', () => {
		render(PortJack, { name: 'Te1/0/4', speedMbps: 10_000, state: 'up', active: true });
		expect(screen.getByRole('img', { name: `Te1/0/4, 10G, ${t('state.up')}, ${t('active')}` })).toBeTruthy();
		cleanup();
		render(PortJack, { name: 'eth3', state: 'down' });
		expect(screen.getByRole('img', { name: `eth3, ${t('speedUnknown')}, ${t('state.down')}` })).toBeTruthy();
	});
});

describe('PortStrip', () => {
	it('is one tab stop with arrow-key navigation and selection', async () => {
		const onselect = vi.fn();
		render(PortStrip, { ariaLabel: 'ports', onselect, ports: ['Te1/0/1', 'Te1/0/2', 'Te1/0/3'].map((name) => ({ key: name, name, speedMbps: 10_000, state: 'up' })) });
		const buttons = within(screen.getByRole('group', { name: 'ports' })).getAllByRole('button');
		expect(buttons.map((button) => button.tabIndex)).toEqual([0, -1, -1]);
		buttons[0].focus();
		await fireEvent.keyDown(buttons[0], { key: 'ArrowRight' });
		expect(document.activeElement).toBe(buttons[1]);
		await fireEvent.keyDown(buttons[1], { key: 'End' });
		expect(document.activeElement).toBe(buttons[2]);
		await fireEvent.click(buttons[2]);
		expect(onselect).toHaveBeenCalledWith(expect.objectContaining({ key: 'Te1/0/3' }));
	});
});

describe('PhysicalPathSection', () => {
	it('never requests physical infrastructure for tenants', async () => {
		auth.set({ ...get(auth), isSystemAdmin: false });
		const view = render(PhysicalPathSection, { kind: 'instance', id: 'server-1' });
		await Promise.resolve();
		expect(api.getPhysicalPath).not.toHaveBeenCalled();
		expect(view.container.textContent?.trim()).toBe('');
	});

	it('stays collapsed without a request until an admin opens it', async () => {
		localStorage.removeItem('afterglow.physicalPaths.open');
		render(PhysicalPathSection, { kind: 'instance', id: 'server-1' });
		await Promise.resolve();
		expect(api.getPhysicalPath).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: t('section.show') }));
		await vi.waitFor(() => expect(api.getPhysicalPath).toHaveBeenCalledTimes(1));
		expect(localStorage.getItem('afterglow.physicalPaths.open')).toBe('1');
		localStorage.removeItem('afterglow.physicalPaths.open');
	});

	it('shows evidenced cables with both port ends and an unknown-peer stub', async () => {
		localStorage.setItem('afterglow.physicalPaths.open', '1');
		render(PhysicalPathSection, { kind: 'instance', id: 'server-1' });
		await vi.waitFor(() => expect(screen.getByTestId('physical-path-view')).toBeTruthy());
		expect(api.getPhysicalPath).toHaveBeenCalledTimes(1);
		expect(api.getPhysicalPath).toHaveBeenCalledWith('instance', 'server-1', 'token-a', 'project-a');
		const cables = screen.getByRole('list', { name: t('cables.title') });
		const rows = within(cables).getAllByRole('listitem');
		expect(rows[0].textContent).toContain('eth0');
		expect(rows[0].textContent).toContain('Te1/0/1');
		expect(rows[0].textContent).toContain(t('cable.verified'));
		expect(rows[1].textContent).toContain(t('cable.declared'));
		expect(rows[1].textContent).toContain('VLAN 100-110');
		// eth3 has no evidence: a labelled stub, never a drawn cable.
		expect(screen.getAllByLabelText(t('cable.unknown')).length).toBe(1);
		expect(screen.getByRole('link', { name: `${t('switch.open')}: Core One` }).getAttribute('href')).toBe('/admin/infrastructure-topology/switches/switch%3Acore1');
	});

	it('reports partial evidence and the observer being off', async () => {
		localStorage.setItem('afterglow.physicalPaths.open', '1');
		api.getPhysicalPath.mockResolvedValue(instancePath({ observer_enabled: false, errors: ['agents_unavailable'] }));
		render(PhysicalPathSection, { kind: 'network', id: 'net-1' });
		await vi.waitFor(() => expect(screen.getByText(t('section.observerOff'))).toBeTruthy());
		expect(screen.getByText(t('section.partial', { errors: t('error.agents_unavailable') }))).toBeTruthy();
	});
});

describe('SwitchDetail', () => {
	it('renders the chassis, port detail, VLANs, uplinks and attached workloads', async () => {
		render(SwitchDetail, { switchId: 'switch:core1' });
		await vi.waitFor(() => expect(screen.getByRole('group', { name: t('switch.portsAria', { name: 'Core One' }) })).toBeTruthy());
		expect(api.getPhysicalSwitch).toHaveBeenCalledWith('switch:core1', 'token-a', 'project-a');
		const strip = screen.getByRole('group', { name: t('switch.portsAria', { name: 'Core One' }) });
		expect(within(strip).getAllByRole('button')).toHaveLength(4);
		// First cabled port is preselected.
		expect(screen.getByRole('heading', { name: /Te1\/0\/1/ })).toBeTruthy();
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/48/ }));
		expect(screen.getByText(t('switch.uplinks'))).toBeTruthy();
		expect(screen.getByText('Core Two')).toBeTruthy();
		expect(within(screen.getByRole('list', { name: t('switch.vlans') })).getAllByRole('listitem')).toHaveLength(4);
		expect(screen.getByText(`${t('switch.instances', { count: '1' })} · ${t('switch.routers', { count: '1' })} · ${t('switch.dhcp', { count: '0' })}`)).toBeTruthy();
	});
});

describe('SwitchDetail port VLANs', () => {
	const openStrip = async () => {
		render(SwitchDetail, { switchId: 'switch:core1' });
		const name = t('switch.portsAria', { name: 'Core One' });
		await vi.waitFor(() => expect(screen.getByRole('group', { name })).toBeTruthy());
		return screen.getByRole('group', { name });
	};

	it('labels every jack with its VLAN and source, and says "not collected" without evidence', async () => {
		const strip = await openStrip();
		const label = (port: RegExp) => within(strip).getByRole('button', { name: port }).getAttribute('aria-label') ?? '';
		expect(label(/Te1\/0\/1,/)).toContain(`${t('vlan.accessValue', { vlan: '20' })} (${t('vlan.source.snmp')})`);
		expect(label(/Te1\/0\/2,/)).toContain(`${t('vlan.mode.trunk')} · ${t('vlan.nativeValue', { vlan: '1' })}`);
		expect(label(/Te1\/0\/2,/)).toContain(`(${t('vlan.source.declared')})`);
		expect(label(/Te1\/0\/3,/)).toContain(t('vlan.notCollected'));
		// Rack badges: access VLAN number, T for trunk, nothing where nothing was collected.
		expect([...strip.querySelectorAll('.badge')].map((node) => node.textContent)).toEqual(['20', 'T', 'T']);
	});

	it('shows the merged VLAN, each evidence row with its source, and the not-collected state', async () => {
		const strip = await openStrip();
		// Te1/0/1 is preselected: an SNMP-measured access port.
		const facts = screen.getByTestId('port-vlan');
		expect(facts.textContent).toContain(t('vlan.mode.access'));
		expect(facts.textContent).toContain('20');
		const rows = () => within(screen.getByRole('list', { name: t('vlan.evidence') })).getAllByRole('listitem');
		expect(rows()).toHaveLength(1);
		expect(rows()[0].textContent).toContain(t('vlan.basis.q_bridge'));
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/2,/ }));
		expect(rows().map((row) => row.textContent)).toEqual([expect.stringContaining(t('vlan.basis.lldp_host')), expect.stringContaining(t('vlan.basis.operator'))]);
		expect(rows()[0].textContent).toContain('PVID 1');
		expect(rows()[1].textContent).toContain('uplink to rack B');
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/3,/ }));
		expect(screen.getByTestId('port-vlan-none').textContent).toBe(t('vlan.notCollectedHelp'));
		expect(screen.queryByTestId('port-vlan')).toBeNull();
	});

	it('lists which ports carry each VLAN and filters by VLAN id', async () => {
		const strip = await openStrip();
		const table = screen.getByRole('list', { name: t('switch.vlans') });
		const rows = () => within(table).getAllByRole('listitem').map((row) => row.textContent ?? '');
		expect(rows()).toHaveLength(4);
		expect(rows()[1]).toContain('servers');
		expect(rows()[1]).toContain(`${t('vlan.tagging.tagged')} · ${t('vlan.source.snmp')}`);
		expect(rows()[3]).toContain('2000-4094');
		expect(screen.getByTestId('vlan-snmp-status').textContent).toContain(t('vlan.snmp.fresh', { at: '' }).trim());
		expect(screen.getByText(t('vlan.coverage', { known: '3', total: '4' }))).toBeTruthy();
		const filter = screen.getByLabelText(t('vlan.filter'));
		await fireEvent.input(filter, { target: { value: '20' } });
		expect(rows()).toHaveLength(1);
		expect(rows()[0]).toContain('Te1/0/48');
		expect(rows()[0]).toContain('Te1/0/1');
		// Ports that do not carry VLAN 20 are dimmed on the chassis.
		expect([...strip.querySelectorAll('.jack')].map((node) => node.classList.contains('muted'))).toEqual([false, true, true, false]);
		await fireEvent.input(filter, { target: { value: '3000' } });
		expect(rows()).toEqual([expect.stringContaining('2000-4094')]);
		await fireEvent.input(filter, { target: { value: '999' } });
		expect(rows()).toEqual([t('vlan.filterEmpty', { vlan: '999' })]);
		await fireEvent.input(filter, { target: { value: 'abc' } });
		expect(screen.getByText(t('vlan.filterInvalid'))).toBeTruthy();
		expect(rows()).toHaveLength(4);
	});

	it('explains why nothing is polled when SNMP is not set up', async () => {
		const detail = switchDetail();
		api.getPhysicalSwitch.mockResolvedValue({ ...detail, vlans: [], vlan_ranges: [], vlan_source: 'none', vlan_collection: { ...detail.vlan_collection!, snmp: { state: 'unconfigured', error: null, captured_at: null, membership: null, warnings: [] } } });
		await openStrip();
		expect(screen.getByTestId('vlan-snmp-status').textContent).toBe(t('vlan.snmp.unconfigured'));
		expect(screen.getByText(t('vlan.noneCollected'))).toBeTruthy();
	});

	it('declares, updates and deletes the VLANs of the selected port', async () => {
		const strip = await openStrip();
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/3,/ }));
		await fireEvent.click(screen.getByText(t('vlan.declare.title')));
		await fireEvent.input(document.getElementById('vlan-access')!, { target: { value: '30' } });
		await fireEvent.click(screen.getByRole('button', { name: t('vlan.declare.submit') }));
		await vi.waitFor(() => expect(api.createDeclaredPortVlan).toHaveBeenCalledTimes(1));
		expect(api.createDeclaredPortVlan).toHaveBeenCalledWith({ switch_id: 'switch:core1', switch_port: 'Te1/0/3', mode: 'access', access_vlan: 30, native_vlan: null, tagged_vlans: null, note: null }, 'token-a', 'project-a');
		await vi.waitFor(() => expect(api.getPhysicalSwitch).toHaveBeenCalledTimes(2));
		expect(ui.success).toHaveBeenCalledWith(t('vlan.declare.saved'));

		// Te1/0/2 already has a declaration: the form starts from it and saves as an update.
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/2,/ }));
		await fireEvent.click(screen.getByText(t('vlan.declare.edit')));
		const tagged = document.getElementById('vlan-tagged') as HTMLInputElement;
		expect(tagged.value).toBe('100-110');
		await fireEvent.input(tagged, { target: { value: '100-120' } });
		await fireEvent.click(screen.getByRole('button', { name: t('vlan.declare.submit') }));
		await vi.waitFor(() => expect(api.updateDeclaredPortVlan).toHaveBeenCalledTimes(1));
		expect(api.updateDeclaredPortVlan).toHaveBeenCalledWith('vlan-declared-2', { switch_id: 'switch:core1', switch_port: 'Te1/0/2', mode: 'trunk', access_vlan: null, native_vlan: 1, tagged_vlans: '100-120', note: 'uplink to rack B' }, 'token-a', 'project-a');
		await vi.waitFor(() => expect(screen.getByRole('button', { name: t('vlan.declare.delete') })).toBeTruthy());
		await fireEvent.click(screen.getByRole('button', { name: t('vlan.declare.delete') }));
		await vi.waitFor(() => expect(api.deleteDeclaredPortVlan).toHaveBeenCalledWith('vlan-declared-2', 'token-a', 'project-a'));
		expect(ui.confirm).toHaveBeenCalledWith(t('vlan.declare.deleteConfirm', { port: 'Te1/0/2' }), { confirmLabel: t('declared.delete') });
	});

	it('keeps the declaration when the delete is not confirmed and reports a failed save', async () => {
		ui.confirm.mockResolvedValue(false);
		api.updateDeclaredPortVlan.mockRejectedValue(new Error('boom'));
		const strip = await openStrip();
		await fireEvent.click(within(strip).getByRole('button', { name: /Te1\/0\/2,/ }));
		await fireEvent.click(screen.getByText(t('vlan.declare.edit')));
		await fireEvent.click(screen.getByRole('button', { name: t('vlan.declare.delete') }));
		await vi.waitFor(() => expect(ui.confirm).toHaveBeenCalledTimes(1));
		expect(api.deleteDeclaredPortVlan).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: t('vlan.declare.submit') }));
		await vi.waitFor(() => expect(ui.error).toHaveBeenCalledWith(t('declared.failed', { error: 'Error: boom' })));
	});
});

describe('PortPill', () => {
	it('appends the evidenced VLAN after the speed and omits it when not collected', async () => {
		const { default: PortPill } = await import('../PortPill.svelte');
		const view = render(PortPill, { label: 'Te1/0/4', speedMbps: 10_000, state: 'up', vlan: 'VLAN 20' });
		expect(view.container.textContent?.replace(/\s+/g, ' ')).toMatch(/Te1\/0\/4 \| 10G \| ?VLAN 20/);
		expect(view.container.querySelector('.vlan')?.textContent).toBe('VLAN 20');
		cleanup();
		const bare = render(PortPill, { label: 'Te1/0/5', speedMbps: 10_000, state: 'up' });
		expect(bare.container.querySelector('.vlan')).toBeNull();
	});
});
