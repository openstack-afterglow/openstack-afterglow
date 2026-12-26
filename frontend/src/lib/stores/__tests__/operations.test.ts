import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get }, getBaseUrl: () => 'http://localhost:8000' }));

import { ApiError } from '$lib/api/errors';
import { publishMutation, publishRead } from '$lib/operations/events';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { toast } from '$lib/stores/toast';
import { createOperations, SLOW_AFTER_MS, WATCH_LIMIT_MS } from '../operations.svelte';

const STORAGE = 'afterglow_operations_v1';
const NOW = Date.parse('2026-12-26T00:00:00Z');
const initialAuth = get(auth);

function signIn(values: Partial<typeof initialAuth> = {}) {
	auth.set({ ...initialAuth, token: 't', sessionId: 's', userId: 'u', projectId: 'p', domainId: 'd', identityDomainId: 'd', ...values });
	authReady.set(true);
}
/** Provider state by path; anything else is a failure to answer. */
let provider: Record<string, unknown>;
let store: ReturnType<typeof createOperations>;
let unmount: () => void;
const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const asked = () => mocks.get.mock.calls.map(([path]) => String(path).replace('/api/v1', ''));
const only = () => store.list[0];
const item = () => store.list[0].items[0];
function send(method: string, path: string, body?: unknown, response?: unknown, { sentAt = Date.now(), answeredAt = Date.now(), projectId = 'p' as string | undefined } = {}) {
	publishMutation({ method, path: `/api/v1${path}`, body, response, token: 't', projectId, sentAt, answeredAt });
}
const createVolume = (id = 'v1', name = 'data') => send('POST', '/volumes', { name }, { id, name });
function reload(): void {
	unmount();
	store = createOperations();
	unmount = store.mount();
	store.setShown(true);
}
function visibility(value: 'visible' | 'hidden'): void {
	Object.defineProperty(document, 'visibilityState', { configurable: true, value });
	document.dispatchEvent(new Event('visibilitychange'));
}
const messages = () => get(toast).map((entry) => entry.message);

beforeEach(() => {
	vi.useFakeTimers({ now: NOW });
	sessionStorage.clear();
	provider = {};
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		const answer = provider[path.replace('/api/v1', '')];
		if (answer === undefined) throw new ApiError(404, 'not found', 'instance_not_found');
		if (answer instanceof Error) throw answer;
		return answer;
	});
	signIn();
	projectSwitching.set(false);
	logoutInProgress.set(false);
	store = createOperations();
	unmount = store.mount();
	store.setShown(true);
});
afterEach(() => {
	unmount();
	for (const entry of get(toast)) toast.remove(entry.id);
	Reflect.deleteProperty(document, 'visibilityState');
	vi.useRealTimers();
	authReady.set(false);
	auth.set(initialAuth);
});

describe('following a change', () => {
	it('asks nothing without operations', async () => {
		await settle(10 * 60_000);
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('is done only when the provider says so, and stops asking then', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		expect(item()).toMatchObject({ name: 'data', state: 'running' });
		await settle(2000);
		expect(item()).toMatchObject({ state: 'running', status: 'creating' });
		provider['/volumes/v1'] = { id: 'v1', status: 'available' };
		await settle(5000);
		expect(item().state).toBe('done');
		expect(only().finishedAt).not.toBeNull();
		const count = mocks.get.mock.calls.length;
		await settle(10 * 60_000);
		expect(mocks.get).toHaveBeenCalledTimes(count);
		expect(new Set(asked())).toEqual(new Set(['/volumes/v1']));
	});

	it('asks less and less often while nothing changes', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		await settle(60_000);
		const first = mocks.get.mock.calls.length;
		expect(first).toBeLessThan(12);
		await settle(5 * 60_000);
		expect(mocks.get.mock.calls.length - first).toBeLessThanOrEqual(11);
	});

	it('is complete with the answer for a subnet and asks nothing', async () => {
		send('POST', '/networks/n1/subnets', { name: 'lan' }, { id: 's1', name: 'lan' });
		expect(only()).toMatchObject({ type: 'subnet', instant: true, steps: [] });
		expect(item().state).toBe('done');
		await settle(60_000);
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('says that the state cannot be read and recovers', async () => {
		provider['/volumes/v1'] = new ApiError(503, 'down');
		createVolume();
		await settle(3000);
		expect(item()).toMatchObject({ readable: false, state: 'running' });
		expect(only().finishedAt).toBeNull();
		provider['/volumes/v1'] = { id: 'v1', status: 'available' };
		store.refresh(only().id);
		await settle();
		expect(item()).toMatchObject({ readable: true, state: 'done' });
	});

	it('keeps a failure with the reason of the provider', async () => {
		provider['/instances/i1/status'] = { status: 'ERROR', task_state: null };
		provider['/instances/i1'] = { fault: { message: 'No valid host was found.' } };
		send('POST', '/instances/i1/start');
		await settle(3000);
		expect(item()).toMatchObject({ state: 'failed', reason: 'noHost' });
		store.clearFinished();
		expect(store.list).toHaveLength(1);
		store.dismiss(only().id);
		expect(store.list).toHaveLength(0);
	});

	it('takes the name of a deleted resource from lists that were shown before', async () => {
		publishRead([{ id: 'v1', name: 'old data' }]);
		publishRead({ items: [{ id: 'n1', name: 'lan' }] });
		send('DELETE', '/volumes/v1');
		send('DELETE', '/networks/n1');
		expect(store.list.map((entry) => entry.items[0].name)).toEqual(['old data', 'lan']);
		await settle(3000);
		expect(item().state).toBe('done');
	});

	it('replaces the card about the same resource', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		await settle(5000);
		send('DELETE', '/volumes/v1');
		expect(store.list.map((entry) => entry.action)).toEqual(['delete']);
		expect(item().name).toBe('v1');
	});

	it('says when it takes long and stops looking in the end', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		await settle(SLOW_AFTER_MS + 60_000);
		expect(item()).toMatchObject({ state: 'attention', reason: 'slow' });
		await settle(WATCH_LIMIT_MS);
		expect(item()).toMatchObject({ state: 'unknown', reason: 'lost' });
		const count = mocks.get.mock.calls.length;
		await settle(60 * 60_000);
		expect(mocks.get).toHaveBeenCalledTimes(count);
	});

	it('pauses in a hidden tab and looks again when it is back', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		visibility('hidden');
		await settle(60_000);
		expect(mocks.get).not.toHaveBeenCalled();
		visibility('visible');
		await settle();
		expect(mocks.get).toHaveBeenCalledTimes(1);
	});
});

describe('several resources of one action', () => {
	it('are one card with a count', async () => {
		for (const id of ['a', 'b', 'c']) {
			send('DELETE', `/volumes/${id}`, undefined, undefined, { sentAt: Date.now(), answeredAt: Date.now() + 100 });
			await settle(100);
		}
		expect(store.list).toHaveLength(1);
		expect(only().items).toHaveLength(3);
		provider['/volumes/b'] = { status: 'error_deleting' };
		await settle(5000);
		expect(only().items.map((entry) => entry.state)).toEqual(['done', 'failed', 'done']);
	});

	it('are several cards when a person did them one after the other', async () => {
		createVolume('a');
		await settle(3000);
		createVolume('b');
		expect(store.list).toHaveLength(2);
	});

	it('do not become a burst of requests, and all get their turn', async () => {
		const ids = Array.from({ length: 23 }, (_, index) => `v${index}`);
		for (const id of ids) provider[`/volumes/${id}`] = { status: 'deleting' };
		send('POST', '/admin/volumes/bulk-delete', { volume_ids: ids }, { results: ids.map((id) => ({ id, ok: true })) });
		for (const id of ids) provider[`/admin/volumes/${id}`] = { status: 'deleting' };
		await settle(2000);
		expect(mocks.get).toHaveBeenCalledTimes(5);
		await settle(9000);
		expect(new Set(asked()).size).toBe(23);
		for (const id of ids) delete provider[`/admin/volumes/${id}`];
		await settle(60_000);
		expect(only().items.every((entry) => entry.state === 'done')).toBe(true);
	});
});

describe('requests that report their own progress', () => {
	const start = (attended = false) => store.stream({ type: 'instance', action: 'create', name: 'web', reader: 'instance', steps: ['boot_volume_creating', 'server_creating', 'completed'], attended });
	it('shows the steps of the service and its end', () => {
		const handle = start();
		handle.update({ step: 'server_creating' });
		handle.update({ step: 'unknown_step' });
		expect(only()).toMatchObject({ step: 'server_creating', finishedAt: null });
		handle.finish({ state: 'done' });
		expect(only()).toMatchObject({ step: 'completed' });
		expect(only().finishedAt).not.toBeNull();
		expect(mocks.get).not.toHaveBeenCalled();
	});
	it('waits for the page that shows the same progress to go', () => {
		const handle = start(true);
		expect(store.list).toHaveLength(0);
		handle.release();
		expect(store.list).toHaveLength(1);
	});
	it('asks the provider after a reload', async () => {
		start().update({ step: 'server_creating' });
		reload();
		expect(only()).toMatchObject({ steps: [], step: null });
		provider['/instances'] = [{ id: 'i1', name: 'web', status: 'BUILD', created_at: '2026-12-26T00:00:05' }];
		provider['/instances/i1/status'] = { status: 'ACTIVE', task_state: null };
		await settle(100);
		expect(item()).toMatchObject({ state: 'running', status: 'BUILD', target: { id: 'i1' } });
		await settle(3000);
		expect(item().state).toBe('done');
	});
	it('admits that it cannot follow a lost stream without a readable state', () => {
		const handle = store.stream({ type: 'k3sCluster', action: 'rotate', name: 'c', id: 'c1' });
		handle.lose();
		expect(item()).toMatchObject({ state: 'unknown', reason: 'lost' });
	});
});

describe('who may see it', () => {
	beforeEach(() => { provider['/volumes/v1'] = { id: 'v1', status: 'creating' }; });

	it('survives a reload in the same tab', async () => {
		createVolume();
		reload();
		expect(item()).toMatchObject({ name: 'data', state: 'running' });
		await settle();
		expect(asked()).toEqual(['/volumes/v1']);
	});
	it('waits for the session after a reload', async () => {
		createVolume();
		unmount();
		authReady.set(false);
		auth.set(initialAuth);
		store = createOperations();
		unmount = store.mount();
		expect(store.list).toHaveLength(0);
		signIn();
		expect(store.list).toHaveLength(1);
	});
	it('belongs to the project: another one neither shows nor asks it', async () => {
		createVolume();
		projectSwitching.set(true);
		expect(store.list).toHaveLength(0);
		signIn({ projectId: 'other' });
		projectSwitching.set(false);
		await settle(60_000);
		expect(store.list).toHaveLength(0);
		expect(mocks.get).not.toHaveBeenCalled();
		signIn();
		expect(store.list).toHaveLength(1);
	});
	it('belongs to the person: another account and a sign-out remove it', () => {
		createVolume();
		signIn({ userId: 'other', sessionId: 's2' });
		expect(store.list).toHaveLength(0);
		auth.set(initialAuth);
		expect(sessionStorage.getItem(STORAGE)).toBe('[]');
		signIn();
		expect(store.list).toHaveLength(0);
	});
	it('forgets the names of another scope', () => {
		publishRead([{ id: 'v9', name: 'secret name' }]);
		signIn({ projectId: 'other' });
		send('DELETE', '/volumes/v9', undefined, undefined, { projectId: 'other' });
		expect(item().name).toBe('v9');
	});
	it('ignores an answer that belongs to the previous project', () => {
		signIn({ projectId: 'other' });
		createVolume();
		expect(store.list).toHaveLength(0);
	});
	it('drops an answer that arrives after the scope changed', async () => {
		let answer: (value: unknown) => void = () => {};
		mocks.get.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
		createVolume();
		await settle(2000);
		signIn({ projectId: 'other' });
		answer({ id: 'v1', status: 'available' });
		await settle();
		signIn();
		expect(item().state).toBe('running');
	});
	it('drops anything unexpected in the storage of the tab', () => {
		sessionStorage.setItem(STORAGE, JSON.stringify([null, { id: 1 }, { id: 'x', owner: 'y', type: 'nonsense' }, 'text']));
		reload();
		expect(store.list).toHaveLength(0);
		sessionStorage.setItem(STORAGE, 'not json');
		reload();
		expect(store.list).toHaveLength(0);
	});
	it('stores names and ids only', () => {
		send('POST', '/secrets', { name: 's', payload: 'HIDDEN' }, { id: 'x', name: 's' });
		expect(sessionStorage.getItem(STORAGE)).not.toContain('HIDDEN');
	});
});

describe('limits and messages', () => {
	it('keeps running work and failures when there are too many cards', async () => {
		provider['/volumes/v1'] = { id: 'v1', status: 'creating' };
		createVolume();
		for (let index = 0; index < 40; index += 1) {
			await settle(1000);
			send('POST', '/networks', { name: `n${index}` }, { id: `n${index}`, name: `n${index}` });
		}
		expect(store.list).toHaveLength(30);
		expect(store.list[0].type).toBe('volume');
	});
	it('replaces exactly the success message of the same action', async () => {
		send('POST', '/networks', { name: 'lan' }, { id: 'n1', name: 'lan' });
		toast.success('Network created');
		toast.success('Copied');
		toast.error('Something else failed');
		expect(messages()).toEqual(['Copied', 'Something else failed']);
	});
	it('leaves later messages and messages without a card alone', async () => {
		toast.success('Saved');
		send('POST', '/networks', { name: 'lan' }, { id: 'n1', name: 'lan' });
		await settle(1500);
		toast.success('Later');
		expect(messages()).toEqual(['Saved', 'Later']);
	});
	it('shows the message after all when the card stays behind a dialog', async () => {
		store.setShown(false);
		send('POST', '/networks', { name: 'lan' }, { id: 'n1', name: 'lan' });
		toast.success('Network created');
		expect(messages()).toEqual([]);
		await settle(800);
		expect(messages()).toEqual(['Network created']);
	});
});
