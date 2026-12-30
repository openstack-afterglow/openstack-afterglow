import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/instance-traffic';
import { mockNetworkTraffic } from '$lib/mockup/networkTraffic';
import type { TrafficReports, TrafficSection, TrafficTargets } from '$lib/types/networkTraffic';
import InstanceTraffic from '../InstanceTraffic.svelte';

const answer = (path: string) => {
	const [name, query] = path.split('?');
	return mockNetworkTraffic('GET', `/api/v1/network-traffic/${name}`, new URLSearchParams(query), null, 'on');
};
const targets = answer('targets') as TrafficTargets;
const read = vi.fn((section: TrafficSection, query: string): Promise<unknown> => Promise.resolve(answer(`report/${section}?${query}`)));
const ask = <K extends TrafficSection>(section: K, query: string) => read(section, query) as Promise<TrafficReports[K]>;
const list = (name: Parameters<typeof t>[0]) => screen.findByRole('list', { name: t(name) });

beforeEach(() => {
	initLocale('en');
	read.mockClear();
	vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); initLocale('ko'); });

describe('InstanceTraffic', () => {
	it('asks for every panel at once and shows each on its own', async () => {
		const slow = Promise.withResolvers<never>();
		read.mockImplementation((section, query) => (section === 'peers' ? slow.promise : Promise.resolve(answer(`report/${section}?${query}`))) as never);
		render(InstanceTraffic, { owner: 'a', targets, read: ask });
		expect(read.mock.calls.map(call => call[0]).toSorted()).toEqual(['distribution', 'instances', 'overview', 'peers', 'services']);
		await list('services.title');
		expect(screen.queryByRole('list', { name: t('peers.title') })).toBeNull();
		slow.reject(new Error('down'));
		await screen.findByText(t('state.failed'));
		expect(screen.getByRole('list', { name: t('services.title') })).toBeTruthy();
	});

	it('filters by a listed address and never by a combined row', async () => {
		read.mockImplementation((section, query) => Promise.resolve(answer(`report/${section}?${query}`)) as never);
		render(InstanceTraffic, { owner: 'a', targets, read: ask, networkId: 'mock-net-private' });
		const peers = within(await list('peers.title'));
		expect(read.mock.calls.every(call => call[1].includes('network_id=mock-net-private'))).toBe(true);
		expect(peers.getByText(t('list.unlisted')).closest('button')).toBeNull();
		read.mockClear();
		await fireEvent.click(peers.getByText('203.0.113.24'));
		expect(read).toHaveBeenCalledTimes(5);
		expect(read.mock.calls[0][1]).toContain('peer=203.0.113.24');
		await fireEvent.click(await screen.findByRole('button', { name: t('chips.remove', { name: t('chips.peer', { value: '203.0.113.24' }) }) }));
		expect(read.mock.lastCall?.[1]).not.toContain('peer=');
	});

	it('drops the answers and the numbers of another owner', async () => {
		const old = Promise.withResolvers<never>();
		read.mockImplementation(() => old.promise as never);
		const view = render(InstanceTraffic, { owner: 'project-a', targets, read: ask });
		read.mockImplementation(() => new Promise(() => {}) as never);
		await view.rerender({ owner: 'project-b' });
		old.resolve(answer('report/peers?range=24h') as never);
		await old.promise;
		await Promise.resolve();
		expect(screen.queryByText('203.0.113.24')).toBeNull();
	});
});
