import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MOCKUP_SESSION_KEY, MOCKUP_STORAGE_KEY } from './contracts';
import { clearMockupReturn, exitMockup, rememberMockupReturn } from './returnPath';

const origin = 'https://afterglow.test';
const replace = vi.fn();

beforeEach(() => {
	sessionStorage.clear();
	vi.stubGlobal('location', { origin, replace });
	replace.mockClear();
});
afterEach(() => vi.unstubAllGlobals());

describe('example session return', () => {
	it('replaces the example document with the original page and clears only example data', () => {
		sessionStorage.setItem('real-session-fixture', 'retained');
		sessionStorage.setItem(MOCKUP_SESSION_KEY, 'on');
		sessionStorage.setItem(MOCKUP_STORAGE_KEY, 'example');
		rememberMockupReturn(new URL('/dashboard/account?tab=keys#current', origin), '', origin);
		rememberMockupReturn(new URL('/dashboard?tutorial=on', origin), '', origin);
		exitMockup();

		expect(replace).toHaveBeenCalledExactlyOnceWith(`${origin}/dashboard/account?tab=keys#current`);
		expect(sessionStorage.getItem(MOCKUP_SESSION_KEY)).toBeNull();
		expect(sessionStorage.getItem(MOCKUP_STORAGE_KEY)).toBeNull();
		expect(sessionStorage.getItem('real-session-fixture')).toBe('retained');
	});

	it('keeps the launch referrer across example navigation and reloads', () => {
		rememberMockupReturn(null, `${origin}/login?lang=en`, origin);
		rememberMockupReturn(null, `${origin}/docs`, origin);
		exitMockup();
		expect(replace).toHaveBeenCalledWith(`${origin}/login?lang=en`);
	});

	it.each(['', 'https://external.test/', '//external.test/', '/oauth/mcp/authorize', '/logout', '/dashboard?tutorial=admin'])('falls back for an unsafe or absent launch page: %s', (source) => {
		rememberMockupReturn(null, source, origin);
		exitMockup();
		expect(replace).toHaveBeenCalledWith(`${origin}/`);
	});

	it('cleans tutorial selectors and forgets a previous run on explicit off', () => {
		rememberMockupReturn(new URL('/docs?lang=en&tour=vm-create&tutorial=off#learn', origin), '', origin);
		exitMockup();
		expect(replace).toHaveBeenCalledWith(`${origin}/docs?lang=en#learn`);
		rememberMockupReturn(null, `${origin}/login`, origin);
		clearMockupReturn();
		exitMockup();
		expect(replace).toHaveBeenLastCalledWith(`${origin}/`);
	});
});
