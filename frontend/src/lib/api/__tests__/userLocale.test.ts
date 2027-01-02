import { beforeEach, describe, expect, it, vi } from 'vitest';

const { put } = vi.hoisted(() => ({ put: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { put } }));

import { rememberLocale } from '../userLocale';

const owner = { token: 'token', userId: 'user-a', project: 'project' };

describe('rememberLocale', () => {
	beforeEach(() => { put.mockReset(); localStorage.clear(); });

	it('saves once per person and language', async () => {
		put.mockResolvedValue(undefined);
		await rememberLocale('ja', owner);
		await rememberLocale('ja', { ...owner, token: 'renewed' });
		expect(put).toHaveBeenCalledExactlyOnceWith('/api/v1/profile/locale', { locale: 'ja' }, 'token', 'project', { replayOnUnauthorized: false });
		await rememberLocale('ko', owner);
		await rememberLocale('ko', { ...owner, userId: 'user-b' });
		expect(put).toHaveBeenCalledTimes(3);
	});

	it('tries again after a failure without raising it', async () => {
		put.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(undefined);
		await rememberLocale('en', owner);
		await rememberLocale('en', owner);
		expect(put).toHaveBeenCalledTimes(2);
	});
});
