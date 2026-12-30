import { cleanup, render, screen } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/instance-traffic';
import { auth, authReady } from '$lib/stores/auth';
import Page from './+page.svelte';

const { read, ApiError } = vi.hoisted(() => ({
	read: vi.fn(),
	ApiError: class extends Error { constructor(public status: number, message: string) { super(message); } },
}));
vi.mock('$lib/api/client', () => ({ api: { get: read }, ApiError }));
vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/dashboard/network/instance-traffic?instance=foreign') } }));

beforeEach(() => {
	initLocale('en');
	auth.set({ ...get(auth), token: 'x', userId: 'u', projectId: 'p', isSystemAdmin: false });
	authReady.set(true);
	vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); read.mockReset(); initLocale('ko'); });

const answers = (targets: () => unknown) => read.mockImplementation(async (path: string) => {
	if (path.endsWith('/targets')) return targets();
	if (path.endsWith('/access-log')) return { items: [{ at: '2026-12-30T01:00:00Z', username: 'operator', scope: 'project', reason: 'Investigating an outage' }] };
	return new Promise(() => {});
});

describe('project instance traffic page', () => {
	it.each([
		['network_traffic_disabled', 404, 'page.disabled'], ['network_traffic_member_required', 403, 'page.memberRequired'],
		['network_traffic_admin_view_required', 403, 'page.adminRequired'],
	] as const)('explains %s', async (code, status, key) => {
		answers(() => { throw new ApiError(status, code); });
		render(Page);
		expect(await screen.findByText(t(key))).toBeTruthy();
	});
	it('names withheld servers, shows who looked, and does not ask for an instance it cannot see', async () => {
		answers(() => ({ instances: [{ id: 'mine', name: 'web', network_ids: [], project_id: 'p' }], networks: [], withheld_instances: 2 }));
		render(Page);
		expect(await screen.findByText(t('page.withheld', { count: 2 }))).toBeTruthy();
		expect(screen.getByText(t('page.targetMissing'))).toBeTruthy();
		expect(await screen.findByText(/Investigating an outage/)).toBeTruthy();
		expect(read.mock.calls.some(call => String(call[0]).includes('foreign'))).toBe(false);
	});
});
