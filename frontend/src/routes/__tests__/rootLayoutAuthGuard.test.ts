import { cleanup, render, waitFor } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type * as ApiClient from '$lib/api/client';
import { goto } from '$app/navigation';
import { authRestoring, clearAuth, setLoginAuth } from '$lib/stores/auth';
import { inactiveMockupSession } from '$lib/mockup/contracts';
import Layout from '../+layout.svelte';

const mocks = vi.hoisted(() => ({ restore: vi.fn() }));

vi.mock('$app/navigation', () => ({
	afterNavigate: vi.fn(), beforeNavigate: vi.fn(), onNavigate: vi.fn(), goto: vi.fn(),
}));
vi.mock('$app/state', async () => (await import('../../__mocks__/sveltekit/store-page.svelte')).storePage(async () => {
	const { readable } = await import('svelte/store');
	return { page: readable({
		data: {}, state: {}, params: {}, route: { id: '/dashboard/compute/instances' },
		url: new URL('http://localhost/dashboard/compute/instances'),
	}) };
}));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...await importOriginal<typeof ApiClient>(),
	api: { get: vi.fn().mockRejectedValue(new Error('offline')) },
	refreshSession: vi.fn(),
	restoreBrowserSession: mocks.restore,
}));

const children = createRawSnippet(() => ({ render: () => '<main>Protected page</main>' }));
const data = {
	locale: 'en' as const,
	mockup: inactiveMockupSession(),
	siteConfig: {
		site_name: 'Afterglow', site_description: '', logo_path: '', logo_dark_path: '', logo_light_path: '',
		favicon_path: '', refresh_interval_ms: 5000,
		services: {
			magnum: false, manila: false, k3s: false, trove: false,
			swift: false, barbican: false, waygate: false, chat: false, mcp: false,
		},
		runtime: { api_base: '', s3_base: '', grafana_base: '', librechat_base: '' },
	},
};
beforeEach(() => {
	vi.stubGlobal('__APP_VERSION__', 'frontend-test-version');
	vi.mocked(goto).mockClear();
	mocks.restore.mockReset().mockResolvedValue(false);
	sessionStorage.clear();
	clearAuth();
});
afterEach(() => { cleanup(); clearAuth(); authRestoring.set(false); vi.unstubAllGlobals(); });

describe('root layout client authentication guard', () => {
	it('redirects a logged-out protected route to login once the client is ready', async () => {
		render(Layout, { children, data });

		await waitFor(() => expect(goto).toHaveBeenCalledWith('/login', { replaceState: true }));
		expect(mocks.restore).toHaveBeenCalledOnce();
	});

	it('does not redirect while the tab is still restoring a shared session', async () => {
		authRestoring.set(true);
		render(Layout, { children, data });
		await Promise.resolve();

		expect(goto).not.toHaveBeenCalledWith('/login', expect.anything());
	});

	it('does not redirect a logged-in protected route', async () => {
		setLoginAuth({
			token: 'live-access', userId: 'alice', username: 'Alice', projectId: 'project', projectName: 'Project',
			domainId: 'home', identityDomainId: 'home', domainName: 'Home',
		});
		render(Layout, { children, data });
		await Promise.resolve();

		expect(goto).not.toHaveBeenCalledWith('/login', expect.anything());
	});

	it('does not restore the previous browser session on the provider callback', async () => {
		history.replaceState(null, '', '/auth/callback');
		try {
			render(Layout, { children, data });
			await Promise.resolve();
			expect(mocks.restore).not.toHaveBeenCalled();
		} finally {
			history.replaceState(null, '', '/');
		}
	});
});
