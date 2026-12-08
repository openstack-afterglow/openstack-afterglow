import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/svelte';
import { writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ load: vi.fn() }));
vi.mock('$lib/stores/auth', () => {
	const auth = writable({ token: 'test-token' as string | null, projectId: 'test-project', userId: 'admin-a', isSystemAdmin: true });
	let epoch = 0;
	auth.subscribe(() => { epoch += 1; });
	return { auth, getAuthVerificationEpoch: () => epoch };
});
vi.mock('$lib/stores/theme', () => ({ resolvedTheme: writable<'dark' | 'light'>('dark') }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.load } }));
vi.mock('$lib/mockup/transport', () => ({ getActiveMockupProfile: () => null }));
vi.mock('$lib/mockup/state', () => ({ getMockupRevision: () => 0, onMockupRevisionChange: () => () => {} }));

import { invalidateGrafanaContext } from '$lib/stores/grafana';
import Page from './+page.svelte';

beforeEach(() => {
	invalidateGrafanaContext();
	mocks.load.mockReset().mockResolvedValue({
		grafana_url: 'https://grafana.example.com',
		dashboards: { valkey: 'kolla-valkey' },
	});
});

describe('administrator Valkey monitoring page', () => {
	it('embeds the configured Valkey dashboard with every server and database selected', async () => {
		render(Page);
		const frame = (await screen.findByTitle('valkey')) as HTMLIFrameElement;
		const url = new URL(frame.src);
		expect(url.origin).toBe('https://grafana.example.com');
		expect(url.pathname).toBe('/d/kolla-valkey/_');
		expect(url.searchParams.get('var-hostname')).toBe('$__all');
		expect(url.searchParams.get('var-db')).toBe('$__all');
		expect(url.searchParams.get('from')).toBe('now-1h');
		expect(url.searchParams.get('timezone')).toBe('browser');
		expect(url.searchParams.get('refresh')).toBe('auto');
		expect(url.searchParams.has('kiosk')).toBe(true);
	});
});
