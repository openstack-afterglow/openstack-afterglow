import { cleanup, createEvent, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(), withExperience() { return this; } },
	ApiError: class extends Error { status = 500; },
	getBaseUrl: () => 'http://localhost:8000',
}));
vi.mock('$app/state', () => import('../../../../../__mocks__/sveltekit/shallow-history.svelte'));
vi.mock('$app/navigation', () => import('../../../../../__mocks__/sveltekit/shallow-history.svelte'));

import { loadDocument, page } from '../../../../../__mocks__/sveltekit/shallow-history.svelte';
import { t as td } from '$lib/i18n/ns/gpu-resident';
import { t as to } from '$lib/i18n/ns/gpu-operations';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { auth, authReady } from '$lib/stores/auth';
import Page from '../+page.svelte';

const base = '/dashboard/compute/gpu-reservations';
const initialAuth = get(auth);
const lane = (id: string, name: string) => ({
	resident_id: id, name, project_id: 'alpha', instance_id: `srv-${id}`, gpu_profile: 'H100', gpu_count: 1,
	status: 'ready', ready: true, flavor_id: null, image_id: null, network_id: null, boot_volume_size_gb: null,
	floating_ip: `ip-${id}`, last_error_code: null,
});
const settings = { mode: 'resident', can_manage: true, resident_instances: [lane('one', 'Lab one'), lane('two', 'Lab two')], management_account: null, management_public_key: null };
const observed = (row: ReturnType<typeof lane>) => ({
	...row, management: 'managed', phase: 'ready', created_at: new Date().toISOString(), changed_at: new Date().toISOString(),
	check: { checked_at: new Date().toISOString(), state: 'current' }, ssh: 'ok', fixed_ip: null, access_mode: 'public',
	bookings: { current: [], next: null, count: 0 }, resize: null, volumes: { total: 0, working: 0, failed: 0 }, vpn: { enabled: false, gateway: null, last_error_code: null },
});
const volumePath = (id: string) => `/api/v1/gpu-reservations/resident-instances/${id}/volumes`;
const volumeReads = (id: string) => mocks.get.mock.calls.filter(([path]) => path === volumePath(id)).length;
const settingsReads = () => mocks.get.mock.calls.filter(([path]) => path === '/api/v1/gpu-reservations/settings').length;

const panel = () => screen.queryByRole('dialog', { name: td('detail.title') });
const openedPanel = () => screen.findByRole('dialog', { name: td('detail.title') });
// `hidden` because the schedule is inert behind the open panel.
const names = (name: string) => screen.findAllByRole('link', { name, hidden: true });
const timelineName = async (name: string) => (await names(name)).find((link) => link.closest('.lane-card'))!;
const listName = async (name: string) => {
	await fireEvent.click(await screen.findByRole('tab', { name: to('tab.manage') }));
	return (await names(name)).find((link) => !link.closest('.lane-card'))!;
};

function signIn(projectId = 'alpha') {
	auth.set({ ...initialAuth, token: 'test', userId: 'user', sessionId: 'session', projectId, projectName: projectId, canWrite: true, availableProjects: [{ id: projectId, name: projectId }] });
	authReady.set(true);
}

beforeEach(() => {
	loadDocument(base);
	signIn();
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		if (path === '/api/v1/gpu-reservations/booking-quota') return { used: 0, limit: 4, next_release_at: null, next_available_at: null };
		if (path === '/api/v1/gpu-reservations/settings/booking-quota') return { default_limit: null, system_default: 4, users: [] };
		if (path === '/api/v1/gpu-reservations/settings') return structuredClone(settings);
		if (path === '/api/v1/gpu-reservations/capacity') return { profiles: [] };
		if (path.endsWith('/resident-instances/status')) return { observed_at: new Date().toISOString(), residents: settings.resident_instances.map(observed) };
		if (path.startsWith('/api/v1/gpu-reservations/resident-metrics')) return { lanes: [], step_s: 60 };
		if (path.startsWith('/api/v1/gpu-reservations/keys')) return { keys: [] };
		if (path.endsWith('/volumes/loans')) return { loans: [], can_borrow: false, same_project: true };
		if (path.endsWith('/volumes')) return { volumes: [], can_write: true };
		if (path.endsWith('/shared-volumes')) return { enabled: false, node: { ready: false, status: 'none' }, volumes: [], affected: [] };
		if (path === '/api/v1/gpu-reservations/resident-protection') return { defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' }, residents: [] };
		if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [], next_cursor: null };
		if (path.endsWith('/resident-packages/requests/mine')) return { items: [] };
		if (path.startsWith('/api/v1/gpu-reservations/resident-packages/instances/')) return { checked: false, statement: 'unknown', can_manage: true };
		return [];
	});
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); authReady.set(false); auth.set(initialAuth); });

describe('resident detail panel on the GPU schedule', () => {
	it.each([['schedule', timelineName, ''], ['management list', listName, 'tab=manage']])('opens from the %s and returns focus on Escape', async (_where, find, tab) => {
		render(Page);
		const link = await find('Lab one');
		expect(link.getAttribute('href')).toBe(`${base}/resident/one`);
		await fireEvent.click(link);

		const dialog = await openedPanel();
		expect(await within(dialog).findByRole('heading', { name: 'Lab one' })).toBeTruthy();
		expect(window.location.search).toBe(tab ? `?${tab}&resident=one` : '?resident=one');
		expect(within(dialog).getByRole('link', { name: td('detail.openPage') }).getAttribute('href')).toBe(`${base}/resident/one`);
		expect(within(dialog).queryByRole('link', { name: td('detail.back') })).toBeNull();
		await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));
		// Neither a drag nor a click on the name may start a booking.
		expect(screen.getAllByRole('dialog')).toHaveLength(1);

		await fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
		await waitFor(() => expect(panel()).toBeNull());
		expect(window.location.pathname + window.location.search).toBe(tab ? `${base}?${tab}` : base);
		await waitFor(() => expect(document.activeElement).toBe(link));
	});

	it('changes CPU and memory in the panel, and Escape closes only that dialog', async () => {
		const load = mocks.get.getMockImplementation()!;
		mocks.get.mockImplementation(async (path: string) => {
			if (path === '/api/v1/gpu-reservations/settings') return { ...settings, resident_instances: [{ ...lane('one', 'Lab one'), management: 'managed' }] };
			if (path.endsWith('/one/resize')) return { operation: null, can_start: true, confirmation_name: 'Lab one', affected: [] };
			if (path.endsWith('/one/resize/flavors')) return { current: { name: 'small', vcpus: 8, ram_mb: 16384 }, flavors: [] };
			return load(path);
		});
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		const action = await within(await openedPanel()).findByRole('button', { name: td('resize.action') });
		await waitFor(() => expect((action as HTMLButtonElement).disabled).toBe(false));
		await fireEvent.click(action);
		await screen.findByRole('dialog', { name: td('resize.action') });
		await fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
		await waitFor(() => expect(screen.queryByRole('dialog', { name: td('resize.action') })).toBeNull());
		expect(panel()).toBeTruthy();
	});

	it('leaves modified and middle clicks to the browser', async () => {
		render(Page);
		const intercepted: boolean[] = [];
		const record = (event: Event) => { intercepted.push(event.defaultPrevented); event.preventDefault(); };
		window.addEventListener('click', record);
		for (const find of [timelineName, listName]) {
			const link = await find('Lab one');
			intercepted.length = 0;
			for (const init of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
				await fireEvent(link, createEvent.click(link, init));
			}
			expect(intercepted).toEqual(Array(5).fill(false));
			expect(panel()).toBeNull();
			expect(window.location.search).not.toContain('resident');
		}
		window.removeEventListener('click', record);
	});

	it('closes on Back and reopens on Forward', async () => {
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		await openedPanel();
		history.back();
		await waitFor(() => expect(panel()).toBeNull());
		history.forward();
		expect(await within(await openedPanel()).findByRole('heading', { name: 'Lab one' })).toBeTruthy();
	});

	it('goes back once when Escape repeats before the history event arrives', async () => {
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		const back = vi.spyOn(history, 'back');
		const dialog = await openedPanel();
		await fireEvent.keyDown(dialog, { key: 'Escape' });
		await fireEvent.keyDown(dialog, { key: 'Escape' });
		expect(back).toHaveBeenCalledTimes(1);
		await waitFor(() => expect(panel()).toBeNull());
	});

	it('restores the panel after a reload, even when sign-in settles later, and closes in place', async () => {
		authReady.set(false);
		auth.set(initialAuth);
		loadDocument(`${base}?resident=two`);
		render(Page);
		expect(panel()).toBeNull();
		signIn();
		const dialog = await openedPanel();
		expect(await within(dialog).findByRole('heading', { name: 'Lab two' })).toBeTruthy();
		await waitFor(() => expect(page.state.gpuResidentDetail?.owner).toBeTruthy());
		expect(panel()).toBeTruthy();

		const back = vi.spyOn(history, 'back');
		await fireEvent.keyDown(dialog, { key: 'Escape' });
		await waitFor(() => expect(panel()).toBeNull());
		expect(back).not.toHaveBeenCalled();
		expect(window.location.search).toBe('');
	});

	it('keeps zoom, filter and scroll while the panel opens, refreshes and closes', async () => {
		const { container } = render(Page);
		const link = await timelineName('Lab one');
		await fireEvent.click(screen.getByRole('button', { name: tr('timeline.zoomIn') }));
		const search = screen.getByRole('searchbox') as HTMLInputElement;
		await fireEvent.input(search, { target: { value: 'H100' } });
		const scroller = container.querySelector('.timeline-grid')!.parentElement!;
		await tick();
		scroller.scrollLeft = 240;
		const axis = () => [...container.querySelectorAll('.timeline-grid .axis-label, .timeline-grid .axis')].map((node) => node.textContent).join('|');
		const before = axis();
		expect(before).not.toBe('');
		const reads = settingsReads();

		await fireEvent.click(link);
		await within(await openedPanel()).findByRole('heading', { name: 'Lab one' });
		expect(scroller.scrollLeft).toBe(240);
		// Only the detail reads settings; the schedule itself is neither reloaded nor remounted.
		expect(settingsReads()).toBe(reads + 1);
		await fireEvent.click(screen.getByRole('button', { name: '지금 새로고침', hidden: true }));
		await waitFor(() => expect(settingsReads()).toBe(reads + 2));
		await new Promise((resolve) => setTimeout(resolve, 20));
		expect(scroller.scrollLeft).toBe(240);

		history.back();
		await waitFor(() => expect(panel()).toBeNull());
		expect(scroller.isConnected).toBe(true);
		expect(scroller.scrollLeft).toBe(240);
		expect(search.value).toBe('H100');
		expect(axis()).toBe(before);
	});

	it('replaces the content without the previous instance and adds no history entry', async () => {
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		await within(await openedPanel()).findByText('ip-one');
		const depth = history.length;
		const pending = Promise.withResolvers<typeof settings>();
		mocks.get.mockImplementationOnce(() => pending.promise);
		await fireEvent.click(await timelineName('Lab two'));
		expect(within(panel()!).queryByText('Lab one')).toBeNull();
		expect(within(panel()!).queryByText('ip-one')).toBeNull();
		pending.resolve(structuredClone(settings));
		expect(await within(panel()!).findByText('ip-two')).toBeTruthy();
		expect(window.location.search).toBe('?resident=two');
		expect(history.length).toBe(depth);
	});

	it('stops polling when the panel closes', async () => {
		vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] });
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		await waitFor(() => expect(volumeReads('one')).toBe(1));
		await vi.advanceTimersByTimeAsync(31_000);
		expect(volumeReads('one')).toBe(2);
		history.back();
		await waitFor(() => expect(panel()).toBeNull());
		await vi.advanceTimersByTimeAsync(120_000);
		expect(volumeReads('one')).toBe(2);
	});

	it.each([
		['in place', false, { projectId: 'beta' }],
		['with the dashboard remounting the page', true, { projectId: 'beta' }],
		['after another sign-in', true, { sessionId: 'next' }],
	])('closes on a project or session change %s', async (_how, remount, change) => {
		const view = render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		await within(await openedPanel()).findByText('ip-one');
		if (remount) view.unmount();
		auth.update((state) => ({ ...state, ...change }));
		// The auth store drops readiness until the changed session is verified.
		authReady.set(true);
		if (remount) render(Page);
		await waitFor(() => expect(window.location.search).toBe(''));
		expect(panel()).toBeNull();
	});

	it('stays open when only the access token is renewed', async () => {
		render(Page);
		await fireEvent.click(await timelineName('Lab one'));
		await within(await openedPanel()).findByText('ip-one');
		auth.update((state) => ({ ...state, token: 'renewed' }));
		// The auth store drops readiness until the changed session is verified.
		authReady.set(true);
		await new Promise((resolve) => setTimeout(resolve, 20));
		expect(within(panel()!).getByText('ip-one')).toBeTruthy();
	});
});

describe('a booking that ends soon', () => {
	const row = (minutes: number, extra: Record<string, unknown> = {}) => ({
		reservation_id: `ends-${minutes}`, mode: 'resident', resident_id: 'one', gpu_profile: 'H100', gpu_count: 1,
		starts_at: new Date(Date.now() - 3_600_000).toISOString(), ends_at: new Date(Date.now() + minutes * 60_000).toISOString(),
		note: null, status: 'active', revision: 'b'.repeat(32), instance_id: 'srv-one', instance_request: null, last_error_code: null,
		running_after_end: false, can_manage: true, access: null, extension: null, ...extra,
	});
	const reminder = /Lab one.*(연장할 수 있습니다)/;

	it('is announced and opens with the choices for an extension', async () => {
		const load = mocks.get.getMockImplementation()!;
		const booking = row(30);
		mocks.get.mockImplementation(async (path: string) => {
			if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [booking], next_cursor: null };
			if (path.endsWith('/ends-30/extension')) return {
				reservation_id: 'ends-30', starts_at: booking.starts_at, ends_at: booking.ends_at, max_hours: 48, limit: 'next_booking',
				latest_ends_at: new Date(Date.parse(booking.ends_at) + 2 * 3_600_000).toISOString(), extendable: true, blocked_code: null, extension: null,
			};
			return load(path);
		});
		render(Page);
		await screen.findByText(reminder);
		// The button in the list also names the booking; this is the one of the reminder.
		await fireEvent.click(screen.getByRole('button', { name: tr('extend.action') }));
		expect(await screen.findByText(tr('extend.limit.next_booking'))).toBeTruthy();
	});

	it('is not announced for others or while there is time', async () => {
		const load = mocks.get.getMockImplementation()!;
		mocks.get.mockImplementation(async (path: string) => path.startsWith('/api/v1/gpu-reservations?')
			? { items: [row(30, { can_manage: false, status: 'reserved' }), row(90)], next_cursor: null } : load(path));
		render(Page);
		await waitFor(() => expect(document.querySelectorAll('button.block')).toHaveLength(2));
		expect(screen.queryByText(reminder)).toBeNull();
	});
});
