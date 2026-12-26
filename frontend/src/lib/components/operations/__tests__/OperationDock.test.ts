import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), goto: vi.fn(async () => {}) }));
vi.mock('$lib/api/client', async () => ({ api: { get: mocks.get }, ApiError: (await import('$lib/api/errors')).ApiError, getBaseUrl: () => 'http://localhost:8000' }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));

import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/operations';
import { publishMutation } from '$lib/operations/events';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { operations } from '$lib/stores/operations.svelte';
import OperationDock from '../OperationDock.svelte';

const initialAuth = get(auth);
const NOW = Date.parse('2026-12-26T00:00:00Z');
let provider: Record<string, unknown>;
const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);
const cards = () => screen.queryAllByRole('article');
const names = () => cards().map((card) => card.getAttribute('aria-label')!.split(': ')[1]);
const button = (name: string | RegExp) => screen.getByRole('button', { name });
async function send(method: string, path: string, body?: unknown, response?: unknown) {
	publishMutation({ method, path: `/api/v1${path}`, body, response, token: 't', projectId: 'p', sentAt: Date.now(), answeredAt: Date.now() });
	await settle();
}
const network = (name: string) => send('POST', '/networks', { name }, { id: name, name });
const volume = (id: string, status: string) => { provider[`/volumes/${id}`] = { id, status }; return send('POST', '/volumes', { name: id }, { id, name: id }); };
function width(value: number): void {
	Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value });
}

beforeEach(() => {
	vi.useFakeTimers({ now: NOW });
	sessionStorage.clear();
	provider = {};
	mocks.goto.mockClear();
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		const answer = provider[path.replace('/api/v1', '')];
		if (answer === undefined) throw new ApiError(404, 'not found', 'instance_not_found');
		if (answer instanceof Error) throw answer;
		return answer;
	});
	width(1440);
	auth.set({ ...initialAuth, token: 't', sessionId: 's', userId: 'u', projectId: 'p' });
	authReady.set(true);
	projectSwitching.set(false);
	logoutInProgress.set(false);
	render(OperationDock);
});
afterEach(() => {
	for (const entry of operations.list) operations.dismiss(entry.id);
	cleanup();
	document.body.innerHTML = '';
	vi.useRealTimers();
	authReady.set(false);
	auth.set(initialAuth);
});

describe('operation dock', () => {
	it('takes no room without operations', () => expect(screen.queryByRole('region')).toBeNull());

	it('follows a volume from the request to the end', async () => {
		await volume('data', 'creating');
		const card = within(screen.getByRole('article', { name: '볼륨 생성: data' }));
		expect(card.getByRole('status').textContent).toBe(t('state.running'));
		await settle(2000);
		expect(card.getByRole('status').textContent).toContain('생성 중');
		expect(card.getByText(t('elapsed', { minutes: 0, seconds: 2 }))).toBeTruthy();
		expect(screen.getByRole('region').textContent).not.toMatch(/%|단계/);
		provider['/volumes/data'] = { id: 'data', status: 'available' };
		await settle(5000);
		expect(card.getByRole('status').textContent).toBe(t('state.created'));
		await fireEvent.click(card.getByRole('link', { name: t('open') }));
		expect(mocks.goto).toHaveBeenCalledWith('/dashboard/volumes/data');
	});

	it('shows a short finished card for a subnet, without steps, time or percentage, and lets it leave', async () => {
		await send('POST', '/networks/n1/subnets', { name: 'lan' }, { id: 's1', name: 'lan' });
		const card = screen.getByRole('article', { name: '서브넷 생성: lan' });
		expect(within(card).getByRole('status').textContent).toBe(t('state.created'));
		expect(card.textContent).not.toMatch(/%|단계|초/);
		await settle(9000);
		await vi.waitFor(() => expect(cards()).toHaveLength(0));
	});

	it('does not leave while somebody reads it', async () => {
		await network('lan');
		await fireEvent.pointerEnter(screen.getByRole('region'));
		await settle(30_000);
		expect(cards()).toHaveLength(1);
		await fireEvent.pointerLeave(screen.getByRole('region'));
		await settle(9000);
		await vi.waitFor(() => expect(cards()).toHaveLength(0));
	});

	it('words a failure, keeps it and says what to do', async () => {
		provider['/instances/i1/status'] = { status: 'ERROR', task_state: null };
		provider['/instances/i1'] = { fault: { message: 'No valid host was found.' } };
		await send('POST', '/instances/i1/start');
		await settle(3000);
		const card = screen.getByRole('article', { name: '인스턴스 시작: i1' });
		expect(within(card).getByRole('status').textContent).toBe(t('state.failed'));
		expect(within(card).getByText(t('reason.noHost'))).toBeTruthy();
		expect(within(card).getByText(t('hint.noHost'))).toBeTruthy();
		await settle(10 * 60_000);
		expect(cards()).toHaveLength(1);
		await fireEvent.click(button(`${t('dismiss')}: i1`));
		await vi.waitFor(() => expect(cards()).toHaveLength(0));
	});

	it('says when the state cannot be read, without looking active, and asks again on request', async () => {
		await volume('data', 'creating');
		provider['/volumes/data'] = new ApiError(503, 'down');
		await settle(2000);
		expect(screen.getByRole('status').textContent).toBe(t('state.unreadable'));
		expect(screen.getByRole('region').innerHTML).not.toContain('animate-pulse');
		provider['/volumes/data'] = { id: 'data', status: 'available' };
		await fireEvent.click(button(t('retry')));
		await settle();
		expect(screen.getByRole('status').textContent).toBe(t('state.created'));
	});

	it('opens the newest card, folds the others, and sums up what does not fit', async () => {
		for (const id of ['a', 'b', 'c', 'd', 'e', 'f']) { await volume(id, 'creating'); await settle(1000); }
		expect(names()).toEqual(['c', 'd', 'e', 'f']);
		expect(cards().map((card) => within(card).getAllByRole('button')[0].getAttribute('aria-expanded'))).toEqual(['false', 'false', 'false', 'true']);
		expect(screen.getByText(t('summary.running', { count: 6 }), { exact: false })).toBeTruthy();
		const more = button(t('summary.all', { count: 6 }));
		expect(more.getAttribute('aria-expanded')).toBe('false');
		await fireEvent.click(more);
		expect(names()).toEqual(['a', 'b', 'c', 'd', 'e', 'f']);
		await fireEvent.click(button(t('summary.less')));
		expect(cards()).toHaveLength(4);
	});

	it('clears finished operations together and leaves failures and running work', async () => {
		await volume('broken', 'error');
		await settle(3000);
		await volume('running', 'creating');
		await network('one');
		await settle(1000);
		await send('POST', '/keypairs', { name: 'key' }, { name: 'key' });
		await fireEvent.click(button(t('summary.clear')));
		await settle(500);
		expect(names()).toEqual(['broken', 'running']);
	});

	it('counts the resources of one action', async () => {
		for (const id of ['a', 'b', 'c']) await send('DELETE', `/volumes/${id}`);
		expect(names()).toEqual(['a 외 2개']);
		provider['/volumes/b'] = { status: 'error_deleting' };
		await settle(4000);
		expect(screen.getByRole('status').textContent).toBe(t('state.someFailed', { done: 2, total: 3, failed: 1 }));
		expect(screen.getByText(`b: ${t('reason.deleteBlocked')}`)).toBeTruthy();
		expect(screen.getByText('3/3')).toBeTruthy();
	});

	it('has one polite announcement per card, without the running time', async () => {
		await volume('data', 'creating');
		const status = screen.getAllByRole('status');
		expect(status).toHaveLength(1);
		expect(status[0].getAttribute('aria-live')).toBe('polite');
		expect(status[0].textContent).not.toMatch(/\d/);
	});

	it('stands folded and alone on a phone', async () => {
		width(390);
		window.dispatchEvent(new Event('resize'));
		await volume('a', 'creating');
		await settle(1000);
		await volume('b', 'creating');
		await settle(500);
		expect(names()).toEqual(['b']);
		expect(within(cards()[0]).getAllByRole('button')[0].getAttribute('aria-expanded')).toBe('false');
		expect(button(t('summary.all', { count: 2 }))).toBeTruthy();
	});

	it('stands over the actions for selected rows and returns to the edge', async () => {
		await network('a');
		const place = () => screen.getByRole('region', { name: t('label') }).style.getPropertyValue('--dock-bottom');
		expect(place()).toBe('16px');
		const bar = document.createElement('div');
		bar.dataset.bottomBar = '';
		const height = window.innerHeight;
		bar.getBoundingClientRect = () => ({ left: 340, right: 1100, top: height - 80, bottom: height - 20, width: 760, height: 60 }) as DOMRect;
		document.body.append(bar);
		await settle(500);
		expect(place()).toBe('96px');
		expect(button(t('collapse'))).toBeTruthy();
		// A message field in the middle of the page: only the folded card has room over it.
		bar.getBoundingClientRect = () => ({ left: 340, right: 1100, top: height - 460, bottom: height - 100, width: 760, height: 360 }) as DOMRect;
		window.dispatchEvent(new Event('resize'));
		await settle(500);
		expect(button(t('expand'))).toBeTruthy();
		bar.remove();
		await settle(500);
		expect(place()).toBe('16px');
	});

	it('hides behind a wizard and comes back', async () => {
		await volume('data', 'creating');
		const nav = document.createElement('div');
		nav.dataset.tour = 'wizard-nav';
		document.body.append(nav);
		await settle(500);
		expect(document.querySelector<HTMLElement>('[data-operation-dock]')!.style.display).toBe('none');
		nav.remove();
		await settle(500);
		expect(document.querySelector<HTMLElement>('[data-operation-dock]')!.style.display).toBe('');
	});

	it('disappears with the project and the session', async () => {
		await volume('data', 'creating');
		projectSwitching.set(true);
		await settle();
		await waitFor(() => expect(screen.queryByRole('region')).toBeNull());
		auth.update((state) => ({ ...state, projectId: 'other' }));
		projectSwitching.set(false);
		await settle(1000);
		expect(screen.queryByRole('region')).toBeNull();
	});
});
