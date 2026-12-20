import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import InfrastructureTopology from '../InfrastructureTopology.svelte';
import { acceptAuthVerification, auth, getAuthVerificationEpoch, projectSwitching } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/infra-topology';
import { t as tp } from '$lib/i18n/ns/physical-ports';
import { initLocale } from '$lib/i18n/runtime.svelte';
import type * as SvelteReactivity from 'svelte/reactivity';
import { makeCabledSnapshot, makeOverview } from './fixtures';

vi.mock('svelte/reactivity', async importOriginal => ({
	...await importOriginal<typeof SvelteReactivity>(),
	MediaQuery: class { get current() { return true; } },
}));
const { read, submit, cables } = vi.hoisted(() => ({ read: vi.fn(), submit: vi.fn(), cables: vi.fn() }));
vi.mock('$lib/api/infrastructureTopology', () => ({ getInfrastructureTopology: read, submitInfrastructureTrace: submit }));
vi.mock('$lib/api/physicalPaths', () => ({ listPhysicalCables: cables }));

beforeEach(() => {
	initLocale('ko');
	read.mockReset().mockImplementation(() => Promise.resolve(makeCabledSnapshot()));
	cables.mockReset().mockImplementation(() => Promise.resolve(makeOverview()));
	auth.set({ ...get(auth), token: 'token-a', userId: 'user-a', projectId: 'project-a', isSystemAdmin: true });
	expect(acceptAuthVerification(getAuthVerificationEpoch(), {})).toBe(true); projectSwitching.set(false);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const diagram = () => screen.getByRole('region', { name: t('workspace.diagram') });
const inspector = () => screen.getByRole('region', { name: t('workspace.inspector') });
const tag = (root: Element, edge: string, end: 'source' | 'target') => root.querySelector(`[data-port-tag="${edge}"][data-port-tag-end="${end}"] text`)?.textContent;

describe('cable evidence on the infrastructure map', () => {
	it('draws operator-declared cables apart from LLDP ones, with the right port at each cable end', async () => {
		const view = render(InfrastructureTopology);
		await vi.waitFor(() => expect(view.container.querySelector('[data-edge-evidence="operator_declared"]')).toBeTruthy());
		expect(cables).toHaveBeenCalledTimes(1); expect(cables.mock.calls[0].slice(0, 2)).toEqual([get(auth).token, 'project-a']);
		const declared = view.container.querySelector('[data-edge-id="physical:declared:d1"]')!;
		expect(declared.classList.contains('declared')).toBe(true); expect(declared.classList.contains('unknown')).toBe(false);
		expect(declared.getAttribute('data-edge-state')).toBe('declared'); expect(declared.getAttribute('marker-end')).toBeNull(); expect(declared.getAttribute('data-rate')).toBe('unknown');
		expect(view.container.querySelectorAll('[data-edge-evidence="operator_declared"]')).toHaveLength(2);
		expect(view.container.querySelector('[data-edge-id="physical:declared:ghost"]')).toBeNull();
		// Port names sit at the end they belong to, on both directions of an observed LLDP cable.
		expect([tag(view.container, 'physical:declared:d1', 'source'), tag(view.container, 'physical:declared:d1', 'target')]).toEqual(['eno2 | 10G', 'Ethernet9']);
		expect([tag(view.container, 'physical:fabric-link:0:rx', 'source'), tag(view.container, 'physical:fabric-link:0:rx', 'target')]).toEqual(['eno1', 'Ethernet5']);
		// One tag pair per cable: the TX direction is tagged only when it is the selection, and then from its own ends.
		expect(view.container.querySelector('[data-port-tag="physical:fabric-link:0:tx"]')).toBeNull();
		const list = view.container.querySelector('.evidence-list') as HTMLElement;
		await fireEvent.click(list.querySelector('summary')!);
		await fireEvent.click(within(list).getAllByRole('button', { name: /^Ethernet5 → node-a/ })[0]);
		expect([tag(view.container, 'physical:fabric-link:0:tx', 'source'), tag(view.container, 'physical:fabric-link:0:tx', 'target')]).toEqual(['Ethernet5', 'eno1']);
		const legend = screen.getByRole('group', { name: tp('topology.evidence') });
		expect(legend.textContent).toContain(tp('cable.verified')); expect(legend.textContent).toContain(tp('cable.declared')); expect(legend.textContent).toContain(tp('topology.noGuess'));
		// A switch port is drawn as a jack; the declared-only switch is a node of its own.
		expect(view.container.querySelector('[data-node-kind="port"] svg.jack-glyph')).toBeTruthy();
		expect(within(diagram()).getByRole('button', { name: 'mgmt-edge' })).toBeTruthy();
	});

	it('lists each host NIC with its evidenced peer and keeps the rest as an unknown peer', async () => {
		render(InfrastructureTopology);
		await vi.waitFor(() => expect(document.querySelector('[data-edge-evidence="operator_declared"]')).toBeTruthy());
		await fireEvent.click(within(diagram()).getByRole('button', { name: 'node-a' }));
		const nics = within(inspector()).getByRole('region', { name: tp('host.nics') });
		const rows = [...nics.querySelectorAll('.adjacency > li')];
		expect(rows).toHaveLength(3);
		expect(rows[0].textContent).toContain('switch-a'); expect(rows[0].textContent).toContain('Ethernet5'); expect(rows[0].textContent).toContain(tp('cable.verified'));
		expect(rows[1].textContent).toContain('switch-b'); expect(rows[1].textContent).toContain('Ethernet9'); expect(rows[1].textContent).toContain(tp('cable.declared')); expect(rows[1].textContent).toContain('VLAN 100-110');
		expect(rows[2].querySelector('button.peer')).toBeNull();
		expect(within(rows[2] as HTMLElement).getByLabelText(tp('cable.unknown'))).toBeTruthy();
		expect(nics.querySelectorAll('.stub')).toHaveLength(1);
		// A peer opens the device at the far end of that cable.
		await fireEvent.click(rows[1].querySelector('button.peer')!);
		const ports = within(inspector()).getByRole('region', { name: tp('topology.adjacency') });
		expect(ports.textContent).toContain('node-a'); expect(ports.textContent).toContain('eno2'); expect(ports.textContent).toContain(tp('cable.declared'));
	});

	it('shows a declared cable and a declared-only switch as declarations, not observations', async () => {
		const view = render(InfrastructureTopology);
		await vi.waitFor(() => expect(view.container.querySelector('[data-edge-evidence="operator_declared"]')).toBeTruthy());
		const list = view.container.querySelector('.evidence-list') as HTMLElement;
		await fireEvent.click(list.querySelector('summary')!);
		await fireEvent.click(within(list).getByRole('button', { name: /eno2 ↔ Ethernet9/ }));
		expect(within(inspector()).getByText(tp('topology.declaredCable'))).toBeTruthy();
		const ends = within(inspector()).getByRole('group', { name: tp('topology.cableEnds') });
		expect(ends.textContent).toContain('node-a'); expect(ends.textContent).toContain('eno2'); expect(ends.textContent).toContain('Ethernet9');
		expect(inspector().textContent).toContain('physnet1'); expect(inspector().textContent).toContain('patch panel A3'); expect(inspector().textContent).toContain('100-110');
		await fireEvent.click(within(diagram()).getByRole('button', { name: 'mgmt-edge' }));
		expect(within(inspector()).getByText(tp('switch.declared'))).toBeTruthy();
		const ports = within(inspector()).getByRole('region', { name: tp('topology.adjacency') });
		expect(ports.textContent).toContain('Gi0/7'); expect(ports.textContent).toContain('node-c'); expect(ports.textContent).toContain('eno9');
	});

	it('keeps LLDP-observed cables and says so when declared cables cannot be read', async () => {
		cables.mockRejectedValue(new Error('unavailable'));
		const view = render(InfrastructureTopology);
		await vi.waitFor(() => expect(screen.getByText(tp('topology.cablesUnavailable'))).toBeTruthy());
		expect(view.container.querySelector('[data-edge-evidence="operator_declared"]')).toBeNull();
		expect(view.container.querySelectorAll('[data-edge-evidence="lldp"]').length).toBeGreaterThan(0);
		await fireEvent.click(within(diagram()).getByRole('button', { name: 'node-a' }));
		const rows = [...within(inspector()).getByRole('region', { name: tp('host.nics') }).querySelectorAll('.adjacency > li')];
		expect(rows[0].textContent).toContain(tp('cable.verified')); expect(rows[1].querySelector('.stub')).toBeTruthy();
	});

	it('reports partial evidence and never requests cables for a non-admin', async () => {
		cables.mockResolvedValue({ ...makeOverview(), errors: ['declared_store_unavailable'] });
		render(InfrastructureTopology);
		await vi.waitFor(() => expect(screen.getByText(tp('section.partial', { errors: tp('error.declared_store_unavailable') }))).toBeTruthy());
		cleanup(); cables.mockClear(); read.mockClear();
		auth.update(state => ({ ...state, isSystemAdmin: false }));
		render(InfrastructureTopology); await Promise.resolve(); await Promise.resolve();
		expect(screen.getByText(t('denied'))).toBeTruthy(); expect(cables).not.toHaveBeenCalled();
	});
});
