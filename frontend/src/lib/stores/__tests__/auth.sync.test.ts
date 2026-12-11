import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';

const listeners: EventListenerOrEventListenerObject[] = [];
const originalAddEventListener = window.addEventListener.bind(window);
const postMessage = vi.fn();
let channel: TestChannel;

class TestChannel {
	readonly postMessage = postMessage;
	onmessage: ((event: MessageEvent) => void) | null = null;

	constructor(readonly name: string) { channel = this; }

	receive(data: unknown) {
		this.onmessage?.(new MessageEvent('message', { data }));
	}
}

afterEach(() => {
	for (const listener of listeners.splice(0)) window.removeEventListener('storage', listener);
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

beforeEach(() => {
	vi.resetModules();
	localStorage.clear();
	sessionStorage.clear();
	postMessage.mockClear();
	vi.stubGlobal('BroadcastChannel', TestChannel);
	vi.spyOn(window, 'addEventListener').mockImplementation((type, listener, options) => {
		if (type === 'storage') listeners.push(listener);
		originalAddEventListener(type, listener, options);
	});
});

describe('shared browser session', () => {
	it('requests the current session and adopts a newer peer token without rebroadcasting it', async () => {
		const mod = await import('../auth');
		expect(channel.name).toBe('afterglow_auth');
		expect(postMessage).toHaveBeenCalledExactlyOnceWith({ type: 'request' });
		mod.setLoginAuth({ token: 'my-access', domainId: 'team', identityDomainId: 'home', accessExpiresAt: 1000 });
		const peer = { ...get(mod.auth), token: 'peer-access', accessExpiresAt: 2000, projectId: 'peer-project' };
		postMessage.mockClear();

		channel.receive({ type: 'state', logout: null, state: peer });

		expect(get(mod.auth)).toEqual(peer);
		expect(JSON.parse(sessionStorage.getItem(mod.AUTH_STORAGE_KEY)!)).toEqual(peer);
		expect(postMessage).not.toHaveBeenCalled();
	});

	it.each([
		{ label: 'an older expiry', accessExpiresAt: 999, identityDomainId: 'home' },
		{ label: 'no identity domain', accessExpiresAt: 2000, identityDomainId: undefined },
	])('ignores a peer token with $label', async ({ accessExpiresAt, identityDomainId }) => {
		const mod = await import('../auth');
		mod.setLoginAuth({ token: 'my-access', domainId: 'team', identityDomainId: 'home', accessExpiresAt: 1000 });
		const current = get(mod.auth);
		channel.receive({ type: 'state', logout: null, state: { ...current, token: 'peer-access', accessExpiresAt, identityDomainId } });
		expect(get(mod.auth)).toEqual(current);
	});

	it('answers a peer request with current state without announcing a restored token at startup', async () => {
		sessionStorage.setItem('afterglow_auth', JSON.stringify({
			token: 'saved-access', domainId: 'team', identityDomainId: 'home', accessExpiresAt: 2000,
		}));
		const mod = await import('../auth');
		expect(postMessage).toHaveBeenCalledExactlyOnceWith({ type: 'request' });
		mod.setProject('current-project', 'Current Project');
		postMessage.mockClear();

		channel.receive({ type: 'request' });

		expect(postMessage).toHaveBeenCalledExactlyOnceWith({
			type: 'state', logout: null, state: expect.objectContaining({ token: 'saved-access', projectId: 'current-project' }),
		});
	});
});

describe('secret-free cross-tab revocation', () => {
	it('never adopts credentials from a browser-wide storage event', async () => {
		const mod = await import('../auth');
		mod.setAuth({ token: 'my-access' });
		window.dispatchEvent(new StorageEvent('storage', {
			key: 'afterglow_auth', newValue: JSON.stringify({ token: 'other-access' }),
		}));
		expect(get(mod.auth).token).toBe('my-access');
	});

	it('clears this tab when a peer publishes a logout marker', async () => {
		const mod = await import('../auth');
		mod.setLoginAuth({ token: 'my-access' });
		mod.authReady.set(true);
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'logout-event');
		window.dispatchEvent(new StorageEvent('storage', {
			key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'logout-event', storageArea: localStorage,
		}));
		expect(get(mod.auth).token).toBeNull();
		expect(get(mod.authReady)).toBe(false);
		expect(sessionStorage.getItem(mod.AUTH_STORAGE_KEY)).toBeNull();
		// Receiving revocation does not publish another marker.
		expect(localStorage.getItem(mod.AUTH_LOGOUT_EVENT_KEY)).toBe('logout-event');
	});

	it.each([null, 'earlier-logout'])('rejects peer state with logout marker %s before and after handling the latest logout', async (logout) => {
		const mod = await import('../auth');
		mod.setLoginAuth({ token: 'my-access', domainId: 'team', identityDomainId: 'home', accessExpiresAt: 1000 });
		const peer = { ...get(mod.auth), token: 'stale-peer-access', accessExpiresAt: 2000 };
		const message = { type: 'state', logout, state: peer };
		const key = mod.AUTH_LOGOUT_EVENT_KEY;
		localStorage.setItem(key, 'latest-logout');

		channel.receive(message);
		expect(get(mod.auth).token).toBe('my-access');
		window.dispatchEvent(new StorageEvent('storage', {
			key, newValue: 'latest-logout', storageArea: localStorage,
		}));
		channel.receive(message);
		expect(get(mod.auth).token).toBeNull();
		expect(sessionStorage.getItem(mod.AUTH_STORAGE_KEY)).toBeNull();
		expect(mod.hasSessionMarker()).toBe(false);

		channel.receive({ type: 'state', logout: 'latest-logout', state: { ...peer, token: 'new-login' } });
		expect(get(mod.auth).token).toBe('new-login');
	});

	it('ignores sessionStorage events from an iframe', async () => {
		const mod = await import('../auth');
		mod.setAuth({ token: 'my-access' });
		window.dispatchEvent(new StorageEvent('storage', {
			key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'iframe-event', storageArea: sessionStorage,
		}));
		expect(get(mod.auth).token).toBe('my-access');
	});

	it('does not revoke a fresh login for an already acknowledged marker', async () => {
		const mod = await import('../auth');
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'earlier-logout');
		mod.setLoginAuth({ token: 'fresh-access' });
		window.dispatchEvent(new StorageEvent('storage', { key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'earlier-logout' }));
		expect(get(mod.auth).token).toBe('fresh-access');
	});

	it.each(['refresh', 'rescope', 'roles'])(
		'does not acknowledge a queued logout during routine %s updates', async (kind) => {
			const mod = await import('../auth');
			mod.setLoginAuth({ token: 'before-access' });
			localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'queued-logout');
			if (kind === 'refresh') mod.setAuth({ token: 'refreshed-access' });
			else if (kind === 'rescope') mod.setProject('new-project', 'New Project');
			else mod.auth.update((state) => ({ ...state, roles: ['member'] }));
			expect(sessionStorage.getItem('afterglow_auth_logout_seen')).toBeNull();
			window.dispatchEvent(new StorageEvent('storage', {
				key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'queued-logout', storageArea: localStorage,
			}));
			expect(get(mod.auth).token).toBeNull();
			expect(sessionStorage.getItem(mod.AUTH_STORAGE_KEY)).toBeNull();
		},
	);

	it('ignores an older M1 event after a fresh login acknowledged the latest M2', async () => {
		const mod = await import('../auth');
		mod.setLoginAuth({ token: 'before-access' });
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'M1');
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'M2');
		mod.setLoginAuth({ token: 'fresh-access' });
		for (const marker of ['M1', 'M2']) {
			window.dispatchEvent(new StorageEvent('storage', {
				key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: marker, storageArea: localStorage,
			}));
		}
		expect(get(mod.auth)).toMatchObject({ token: 'fresh-access' });
		expect(sessionStorage.getItem('afterglow_auth_logout_seen')).toBe('M2');
	});

	it('keeps a newer queued M2 logout effective after the session only acknowledged M1', async () => {
		const mod = await import('../auth');
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'M1');
		mod.setLoginAuth({ token: 'session-after-M1' });
		localStorage.setItem(mod.AUTH_LOGOUT_EVENT_KEY, 'M2');
		mod.setAuth({ token: 'routine-refresh-after-M2' });
		window.dispatchEvent(new StorageEvent('storage', { key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'M1' }));
		expect(get(mod.auth).token).toBe('routine-refresh-after-M2');
		window.dispatchEvent(new StorageEvent('storage', { key: mod.AUTH_LOGOUT_EVENT_KEY, newValue: 'M2' }));
		expect(get(mod.auth).token).toBeNull();
	});
});
