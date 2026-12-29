import { describe, expect, it, vi } from 'vitest';
import { isSeparatedFeaturePath, isSeparatedSpace } from './separatedSpace';

vi.mock('./auth', async () => ({ auth: (await import('svelte/store')).writable({ domainId: null }) }));

const availableDomains = [
	{ id: 'system-p', name: 'Clients', kind: 'personal' },
	{ id: 'system-a', name: 'Identities', kind: 'account' },
	{ id: 'org', name: 'Personal', kind: 'organization' },
	{ id: 'legacy', name: 'Accounts', kind: 'legacy' },
].map(row => ({ ...row, kind: row.kind as 'personal' | 'account' | 'organization' | 'legacy' }));

describe('separated system spaces', () => {
	it.each([['system-p', true], ['system-a', true], ['org', false], ['legacy', false], ['missing', false]] as const)(
		'uses kind and exact current ID (%s), not name', (domainId, denied) => {
			expect(isSeparatedSpace({ domainId, availableDomains })).toBe(denied);
		},
	);

	it.each([
		['/dashboard/compute/gpu-reservations', true],
		['/dashboard/compute/gpu-reservations/resident/a/settings', true],
		['/dashboard/iam/quotas', true],
		['/dashboard/project-settings', true],
		['/dashboard/instances', false],
		['/dashboard/volumes', false],
		['/dashboard/networks', false],
		['/dashboard/chat/projects', false],
		['/admin/projects', false],
	] as const)('scopes console route filtering to the specified features (%s)', (path, denied) => {
		expect(isSeparatedFeaturePath(path)).toBe(denied);
	});
});
