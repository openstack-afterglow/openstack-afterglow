import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { acceptAuthVerification, auth, getAuthVerificationEpoch, projectSwitching } from '$lib/stores/auth';

const { api } = vi.hoisted(() => ({ api: { get: vi.fn(), post: vi.fn() } }));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error {} }));

import Page from '../+page.svelte';

const storage = { id: 'share-1', name: 'SETTLED_SHARE', status: 'available', size: 10 };
afterEach(cleanup);

describe('file-storage manage independent loading', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		auth.set({ sessionId: 'manage-session', token: 'replacement', accessExpiresAt: null,
			userId: 'user', username: 'user', projectId: 'project', projectName: 'project', availableProjects: [], roles: ['admin'],
			isSystemAdmin: true, canWrite: true, canCreateDomain: false, federated: false, domainId: 'domain-1', domainName: 'Domain',
			identityDomainId: 'domain-1', identityDomainName: 'Domain', isDomainManager: false });
		expect(acceptAuthVerification(getAuthVerificationEpoch(), {})).toBe(true);
		projectSwitching.set(false);
	});

	it('shows storages while the library catalogue is blocked and keeps them when a refresh fails', async () => {
		let storageReads = 0;
		api.get.mockImplementation((path: string) => {
			if (path === '/api/v1/libraries') return new Promise(() => {});
			return ++storageReads === 1 ? Promise.resolve([storage]) : Promise.reject(new Error('down'));
		});
		const { container } = render(Page);
		expect((await screen.findAllByText('SETTLED_SHARE')).length).toBeGreaterThan(0);
		expect(container.querySelector('[data-loading="prebuilt"]')).not.toBeNull();
		expect(container.querySelector('[data-loading="storages"]')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: /새로고침/ }));
		await waitFor(() => expect(storageReads).toBe(2));
		await screen.findByRole('alert');
		expect(screen.getAllByText('SETTLED_SHARE').length).toBeGreaterThan(0);
	});

	it('offers no build action until the storage inventory has arrived', async () => {
		api.get.mockImplementation((path: string) => path === '/api/v1/libraries'
			? Promise.resolve([{ id: 'lib-1', name: 'LIBRARY_ONE', version: '1' }]) : new Promise(() => {}));
		const { container } = render(Page);
		await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
		await Promise.resolve();
		expect(container.querySelector('[data-loading="storages"]')).not.toBeNull();
		expect(screen.queryByText('LIBRARY_ONE')).toBeNull();
	});
});
