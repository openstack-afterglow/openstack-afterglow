import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import type * as DomainsModule from '$lib/api/domains';

const mocks = vi.hoisted(() => ({ get: vi.fn(), list: vi.fn() }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'caller-project', userId: 'admin', isSystemAdmin: true, domainId: 'working', sessionId: 'session' }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false),
	isAdmin: writable(true), isMockAuthActive: () => false,
}));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, prefetch: vi.fn() }, fetchWithAuth: vi.fn(), ApiError: class extends Error {} }));
vi.mock('$lib/api/domains', async importOriginal => ({ ...(await importOriginal<typeof DomainsModule>()), domainsApi: { list: mocks.list } }));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({ createAutoRefresh: () => ({ active: false, intervalSeconds: 60, intervalOptions: [30, 60] }) }));

import ProjectDetail from '../../../../routes/admin/projects/[id]/+page.svelte';
import { page } from '$app/state';
import { auth, authReady, projectSwitching } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/domain-admin';

const domain = { id: 'selected-domain', name: 'Selected domain', enabled: true };
beforeEach(() => {
	mocks.get.mockReset().mockResolvedValue([]);
	mocks.list.mockReset().mockResolvedValue({ items: [domain] });
	auth.set({ token: 'token', projectId: 'caller-project', userId: 'admin', isSystemAdmin: true, domainId: 'working', sessionId: 'session' } as never);
	authReady.set(true); projectSwitching.set(false);
	Object.assign(page, { url: new URL('http://localhost/admin/projects') });
});
afterEach(cleanup);

describe('required IAM domain boundaries', () => {
	it('does not mount project detail inventory under an implicit all-domain scope', async () => {
		render(ProjectDetail);
		await screen.findByText(t('scope.required'));
		expect(mocks.get).not.toHaveBeenCalled();
	});
});
