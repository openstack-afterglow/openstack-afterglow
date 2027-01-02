import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { get, writable } from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/gpu-reservation';
import type { GpuReservation, GpuSshKey, GpuSshKeyRegistry, ResidentInstance, ResidentLaneMetrics } from '$lib/types/gpuReservation';
import { defaultResidentSelection, MAX_RESERVATION_MS, type ReservationSelection } from '$lib/utils/gpuReservationWindow';
import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';

const viewport = vi.hoisted(() => ({ current: false }));
vi.mock('$lib/utils/mobileViewport', () => ({ mobileViewport: viewport }));

vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));

const { mockGet, mockPut, mockPost, mockDelete } = vi.hoisted(() => ({
	mockGet: vi.fn(async (path: string): Promise<unknown> => path.endsWith('/volumes/loans') ? { loans: [], can_borrow: true, same_project: false }
		: path === '/api/v1/volumes' ? [] : { accounts: [] }),
	mockPut: vi.fn(), mockPost: vi.fn(), mockDelete: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mockGet, put: mockPut, post: mockPost, delete: mockDelete },
	ApiError: class ApiError extends Error {},
}));
const track = vi.hoisted(() => vi.fn());
vi.mock('$lib/stores/gpuOperations.svelte', () => ({ gpuOperations: { track } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-token', projectId: 'test-project', userId: 'test-user' }),
	canWrite: writable(true),
	isMockAuthActive: () => false,
}));

import { t as tResident } from '$lib/i18n/ns/gpu-resident';
import { t as tm } from '$lib/i18n/ns/gpu-metrics';
import { timelineHourWidth } from '$lib/utils/gpuTimeline';
import type { HistoryLane } from '$lib/types/gpuReservation';
import { auth } from '$lib/stores/auth';
import GpuAccessPanel from '../GpuAccessPanel.svelte';
import GpuModeSettings from '../GpuModeSettings.svelte';
import GpuResidentReservationForm from '../GpuResidentReservationForm.svelte';
import GpuResidentTimeline from '../GpuResidentTimeline.svelte';
import GpuSshKeysDialog from '../GpuSshKeysDialog.svelte';

const NOW = Math.floor(Date.now() / 300_000) * 300_000;
const HOUR = 3_600_000;
const iso = (offset: number) => new Date(NOW + offset).toISOString();

function reservation(overrides: Partial<GpuReservation> = {}): GpuReservation {
	return {
		reservation_id: 'res-own',
		mode: 'resident',
		resident_id: 'lane-1',
		gpu_profile: 'H100',
		gpu_count: 1,
		starts_at: iso(-HOUR),
		note: null,
		ends_at: iso(2 * HOUR),
		status: 'active',
		revision: 'b'.repeat(32),
		instance_id: 'srv-1',
		instance_request: null,
		last_error_code: null,
		running_after_end: false,
		can_manage: true,
		access: { user: 'alice', host: '203.0.113.7', command: 'ssh alice@203.0.113.7' },
		...overrides,
	};
}

const lane = (id: string, name: string): ResidentInstance => ({
	resident_id: id,
	name,
	gpu_profile: 'H100',
	gpu_count: 1,
	status: 'ready',
	ready: true,
});

const keypairs = [{ name: 'research-key', fingerprint: 'fixture', type: 'ssh' }];
const publicKeyLine = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA research@lab';
const registryPath = '/api/v1/gpu-reservations/keys';
const residentPath = '/api/v1/gpu-reservations/resident';
const sshKey: GpuSshKey = {
	key_id: 'a'.repeat(64), key_type: 'ssh-ed25519', fingerprint: 'SHA256:example1', comment: 'Lab key', created_at: iso(-HOUR),
};

function openBooking(editing: GpuReservation | null, draft?: ReservationSelection & { residentId?: string }, reservations: GpuReservation[] = [], registeredKeys: GpuSshKey[] = [],
	residents = [lane('lane-1', 'gpu-a'), lane('lane-2', 'gpu-b')]) {
	const onsaved = vi.fn();
	const onkeyregistered = vi.fn();
	const view = render(GpuResidentReservationForm, { props: {
		residents, reservations, keypairs,
		registeredKeys, onopenkeys: vi.fn(), onkeyregistered,
		editing, draft, loading: false, now: NOW, timezone: 'UTC', statusLabel: label, onsaved, oncancel: vi.fn(),
	} });
	return { ...view, onsaved, onkeyregistered };
}

const startInput = () => document.querySelector<HTMLInputElement>('#gpu-resident-start')!;
const endInput = () => document.querySelector<HTMLInputElement>('#gpu-resident-end')!;
const saveButton = () => screen.getByRole<HTMLButtonElement>('button', { name: t('reserve.save') });
const label = (status: string) => `status:${status}`;
const blocks = () => screen.getAllByRole('button').filter((button) => button.classList.contains('block'));
const laneTrack = (name: string) => screen.getByRole('group', { name: t('timeline.lane', { name }) });

describe('GpuResidentTimeline', () => {
	const lanes = [lane('lane-1', 'gpu-a'), lane('lane-2', 'gpu-b')];
	const metrics: ResidentLaneMetrics[] = [
		{
			resident_id: 'lane-1',
			name: 'gpu-a',
			gpu_profile: 'H100',
			gpu_count: 1,
			status: 'ready',
			metrics: {
				gpu_util: { unit: '%', status: 'available', series: [{ ts: (NOW - 120_000) / 1000, value: 41.6 }, { ts: (NOW - 60_000) / 1000, value: 50 }] },
			},
		},
	];

	function readings(rows: ResidentLaneMetrics[]) {
		const metricValues = (series: ResidentLaneMetrics['metrics']): HistoryLane['metrics'] => Object.fromEntries(Object.entries(series).map(([key, item]) => [key, { ...item, values: item.series.map(({ value }) => value) }]));
		return new Map(rows.map((row) => [row.resident_id, { ...row, gpu_models: {}, metrics: metricValues(row.metrics), gpu_metrics: Object.fromEntries(Object.entries(row.gpu_metrics ?? {}).map(([index, series]) => [index, metricValues(series)])) }]));
	}

	function mount(extra: Record<string, unknown> = {}) {
		const props = {
			lanes,
			readings: readings(metrics),
			reservations: [
				reservation(),
				reservation({ reservation_id: 'res-other', can_manage: false, access: null, starts_at: iso(4 * HOUR), ends_at: iso(6 * HOUR), status: 'reserved' }),
				reservation({ reservation_id: 'res-cancelled', status: 'cancelled' }),
				reservation({ reservation_id: 'res-far', starts_at: iso(30 * 24 * HOUR), ends_at: iso(30 * 24 * HOUR + HOUR), status: 'scheduled' }),
			],
			now: NOW,
			historyMs: 120 * 24 * HOUR,
			canRegister: true,
			selectedId: null,
			statusLabel: label,
			onregister: vi.fn(),
			onselect: vi.fn(),
			...extra,
		};
		render(GpuResidentTimeline, { props });
		return props;
	}

	it('draws short back-to-back bookings at their exact width and widens only one with room', () => {
		localStorage.setItem('afterglow.calendar.zoom.dense', '0.2');
		try {
			const step = HOUR / 12;
			mount({
				zoomUser: 'dense',
				reservations: [12, 13, 120].map((slot) => reservation({
					reservation_id: `q-${slot}`, starts_at: iso(slot * step), ends_at: iso((slot + 1) * step), status: 'reserved',
				})),
			});
			const exact = timelineHourWidth(window.innerWidth - 570) * 0.2 / 12;
			const widths = blocks().map((block) => parseFloat(block.style.width));
			expect(widths[0]).toBeCloseTo(exact, 3);
			expect(parseFloat(blocks()[0].style.left) + widths[0]).toBeCloseTo(parseFloat(blocks()[1].style.left), 3);
			expect(widths[1]).toBe(8);
			expect(widths[2]).toBe(8);
			expect(blocks()[0].classList.contains('block-tiny')).toBe(true);
			expect(blocks()[0].getAttribute('aria-label')).toBeTruthy();
		} finally {
			localStorage.removeItem('afterglow.calendar.zoom.dense');
		}
	});

	it.each([['1', 0], ['2', 4], ['6', 12]])('draws at zoom %s only guides with room (%i per hour)', (zoom, perHour) => {
		localStorage.setItem('afterglow.calendar.zoom.guides', zoom);
		try {
			mount({ zoomUser: 'guides' });
			const guides = document.querySelector<HTMLElement>('.track-guides');
			if (!perHour) return expect(guides).toBeNull();
			expect(parseFloat(guides!.style.backgroundSize)).toBeCloseTo(timelineHourWidth(window.innerWidth - 570) * Number(zoom) / perHour, 3);
		} finally {
			localStorage.removeItem('afterglow.calendar.zoom.guides');
		}
	});

	it('keeps a single mobile filter surface and shares its conditions with the full-width lanes', async () => {
		viewport.current = true;
		try {
			mount({ lanes: [lanes[0], { ...lanes[1], gpu_profile: 'A100' }] });
			expect(screen.queryByRole('searchbox')).toBeNull();
			expect(document.querySelector('.lane-card .inline-summary')).not.toBeNull();
			await fireEvent.click(screen.getByRole('button', { name: tc('table.filters') }));
			let sheet = within(screen.getByRole('dialog', { name: tc('table.filtersTitle') }));
			await fireEvent.input(sheet.getByRole('searchbox'), { target: { value: 'A100' } });
			await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
			expect(screen.queryByRole('link', { name: 'gpu-a' })).toBeNull();
			expect(screen.getByRole('link', { name: 'gpu-b' })).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: tc('table.filters') }));
			sheet = within(screen.getByRole('dialog', { name: tc('table.filtersTitle') }));
			expect((sheet.getByRole('searchbox') as HTMLInputElement).value).toBe('A100');
		} finally {
			viewport.current = false;
			}
	});

	it('keeps the instance name and address out of the booking block styles, which would stack them on each other', () => {
		mount({ lanes: [{ ...lane('lane-1', 'gpu-a'), floating_ip: '192.0.2.10' }] });
		for (const element of [screen.getByRole('link', { name: 'gpu-a' }), screen.getByText('192.0.2.10')]) expect(element.classList.contains('block')).toBe(false);
	});

	it('draws reservations that had their time inside the window and distinguishes mine from others', () => {
		mount();
		expect(screen.getByRole('link', { name: 'gpu-a' }).getAttribute('href')).toBe('/dashboard/compute/gpu-reservations/resident/lane-1');
		const drawn = blocks();
		// The server lists a cancelled booking only when it had started, with the time until then.
		expect(drawn).toHaveLength(3);
		const cancelled = drawn.filter((block) => block.classList.contains('block-cancelled'));
		expect(cancelled).toHaveLength(1);
		expect(cancelled[0].getAttribute('aria-label')).toContain('cancelled');
		expect(within(drawn[0]).getByText(t('timeline.ownReservation'))).toBeTruthy();
		expect(within(drawn[1]).getByText(t('timeline.otherReservation'))).toBeTruthy();
	});

	it('reports the selected block and marks it pressed', async () => {
		const props = mount({ selectedId: 'res-own' });
		const [own, other] = blocks();
		expect(own.getAttribute('aria-pressed')).toBe('true');
		expect(own.getAttribute('aria-label')).toContain(t('timeline.ownReservation'));
		expect(other.getAttribute('aria-pressed')).toBe('false');
		await fireEvent.click(other);
		expect(props.onselect).toHaveBeenCalledWith('res-other');
	});

	it('names the booker and shows the public note on other users’ blocks, never their key or address', async () => {
		mount({
			username: 'signed-in-reader',
			reservations: [
				reservation({ can_manage: false, note: 'Paper experiment', access: null, booked_by: 'lab-user' }),
				reservation({ reservation_id: 'res-unnamed', can_manage: false, access: null, booked_by: null, starts_at: iso(7_200_000), ends_at: iso(10_800_000) }),
			],
		});
		expect(within(blocks()[0]).getByText('lab-user · Paper experiment')).toBeTruthy();
		expect(within(blocks()[1]).getByText(t('timeline.otherReservation'))).toBeTruthy();
		expect(blocks()[0].textContent).not.toContain('signed-in-reader');
		expect(laneTrack('gpu-b')).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: tc('actionMenu.more') }));
		await fireEvent.click(screen.getByRole('checkbox', { name: t('timeline.bookedOnly') }));
		expect(screen.queryByRole('group', { name: t('timeline.lane', { name: 'gpu-b' }) })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: tc('actionMenu.more') }));
		await fireEvent.input(screen.getByRole('searchbox', { name: t('timeline.search') }), { target: { value: 'gpu-b' } });
		expect(screen.getByText(t('timeline.noMatches'))).toBeTruthy();
	});

	it('switches between the schedule grid and the reservation list', async () => {
		mount({ list: createRawSnippet(() => ({ render: () => '<p>Reservation history</p>' })) });
		await fireEvent.click(screen.getByRole('button', { name: t('timeline.listView') }));
		expect(screen.getByText('Reservation history')).toBeTruthy();
		expect(screen.queryByRole('region', { name: t('timeline.gridView') })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('timeline.gridView') }));
		expect(screen.queryByText('Reservation history')).toBeNull();
		expect(laneTrack('gpu-a')).toBeTruthy();
	});

	it('shows the latest measured value and never invents numbers for a lane without data', () => {
		const gpu_util = metrics[0].metrics.gpu_util!;
		mount({ readings: readings([{ ...metrics[0], metrics: { cpu: gpu_util }, gpu_metrics: { 0: { gpu_util } } }]) });
		const summary = (name: string) => laneTrack(name).previousElementSibling!;
		expect(summary('gpu-a · GPU 0').textContent).toContain('50%');
		expect(summary('gpu-a').textContent).toContain('50%');
		for (const name of ['gpu-b', 'gpu-b · GPU 0']) {
			expect(summary(name).textContent).toContain('—');
			expect(summary(name).querySelector('.summary-value')?.textContent).not.toMatch(/\d%/);
		}
	});

	it('keeps the schedule visible and warns when measurements failed to load', () => {
		mount({ readings: new Map(), metricsError: true });
		expect(screen.getByText(t('timeline.metricsError'))).toBeTruthy();
		expect(blocks()).toHaveLength(3);
	});

	it('keeps secondary actions in one menu and the registration button in the toolbar on every screen', async () => {
		const tutorial = createRawSnippet(() => ({ render: () => '<b data-testid="tour">?</b>' }));
		const refreshInterval = createRawSnippet(() => ({ render: () => '<i data-testid="interval">30</i>' }));
		for (const mobile of [false, true]) {
			viewport.current = mobile;
			try {
				const onopenkeys = vi.fn();
				mount({ tutorial, refreshInterval, onopenkeys });
				expect(document.querySelectorAll('[data-tour="gpu-booking-open"]')).toHaveLength(1);
				expect(screen.queryByTestId('tour')).toBeNull();
				expect(screen.queryByRole('button', { name: t('keys.title') })).toBeNull();
				const more = screen.getByRole('button', { name: tc('actionMenu.more') });
				await fireEvent.click(more);
				const menu = within(screen.getByRole('group', { name: tc('actionMenu.options', { label: tc('actionMenu.more') }) }));
				expect(menu.getByTestId('tour')).toBeTruthy();
				expect(menu.getByTestId('interval')).toBeTruthy();
				if (!mobile) expect(menu.getByRole('group', { name: t('timeline.viewOptions') })).toBeTruthy();
				await fireEvent.click(menu.getByRole('button', { name: t('keys.title') }));
				expect(onopenkeys).toHaveBeenCalledOnce();
				expect(more.getAttribute('aria-expanded')).toBe('false');
			} finally {
				viewport.current = false;
				document.body.replaceChildren();
			}
		}
	});

	it('shows the booking quota as a badge that the registration button describes', () => {
		mount({ quota: { used: 4, limit: 4, next_release_at: null, next_available_at: null } });
		const button = screen.getByRole('button', { name: t('reserve.title') });
		expect(button.querySelector('[data-quota-level="full"]')?.textContent).toContain('4/4');
		expect(button.title).toContain(t('quota.usage', { used: '4', limit: '4' }));
		expect(button.title).toContain(t('quota.full'));
		document.body.replaceChildren();
		mount({ quota: null });
		expect(screen.getByRole('button', { name: t('reserve.title') }).title).toBe(t('quota.unavailable'));
	});

	it('has no range or step buttons, and zooms with its own controls, keys and Ctrl and wheel', async () => {
		localStorage.clear();
		mount({ zoomUser: 'zoom-user' });
		for (const name of ['timeline.rangeWeek', 'timeline.previous', 'timeline.next'] as const) {
			expect(screen.queryByRole('button', { name: t(name) })).toBeNull();
		}
		const region = screen.getByRole('region', { name: t('timeline.gridView') });
		Object.defineProperty(region, 'clientWidth', { configurable: true, value: 1000 });
		const reset = screen.getByRole('button', { name: t('timeline.zoomReset') });
		expect(reset.textContent).toContain('100');
		// Without a measured width nothing is zoomed; the next resize measurement comes from the observer.
		await fireEvent.click(screen.getByRole('button', { name: t('timeline.zoomIn') }));
		const wheel = new WheelEvent('wheel', { bubbles: true, cancelable: true, ctrlKey: true, deltaY: -100 });
		region.dispatchEvent(wheel);
		expect(wheel.defaultPrevented).toBe(true);
		const plain = new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: 100 });
		region.dispatchEvent(plain);
		expect(plain.defaultPrevented).toBe(false);
		const sideways = new WheelEvent('wheel', { bubbles: true, cancelable: true, altKey: true, deltaY: 100 });
		region.dispatchEvent(sideways);
		expect(sideways.defaultPrevented).toBe(true);
	});

	function scheduleTrack(name: string) {
		const track = screen.getByRole('button', { name: t('timeline.registerLane', { name }) });
		vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({ left: -(120 * 24 + (NOW % HOUR) / HOUR) * timelineHourWidth(0), width: 150_000 } as DOMRect);
		return track;
	}

	it('opens nothing from a click on empty time: a booking is drawn by dragging', async () => {
		const props = mount({ reservations: [] });
		await fireEvent.click(scheduleTrack('gpu-b'), { clientX: 8.25 * timelineHourWidth(0), detail: 1 });
		expect(props.onregister).not.toHaveBeenCalled();
	});

	async function drag(track: HTMLElement) {
		const pointer = (type: string, clientX: number) => Object.assign(
			new MouseEvent(type, { bubbles: true, button: 0, clientX }),
			{ pointerId: 1, pointerType: 'mouse', isPrimary: true },
		);
		await fireEvent(track, pointer('pointerdown', 3.25 * timelineHourWidth(0)));
		await fireEvent(track, pointer('pointermove', 7 * timelineHourWidth(0)));
		await fireEvent(track, pointer('pointerup', 7 * timelineHourWidth(0)));
	}
	it('rejects a drag across another owner’s booking, but opens the same window on a free lane', async () => {
		mount({
			onregister: (residentId: string, window: ReservationSelection) => openBooking(null, { ...window, residentId }),
		});
		await drag(scheduleTrack('gpu-a'));
		expect(screen.getByText(t('error.gpu_resident_window_taken'))).toBeTruthy();
		expect(screen.queryByRole('dialog')).toBeNull();
		await drag(scheduleTrack('gpu-b'));
		expect(screen.getByRole('dialog', { name: t('reserve.title') })).toBeTruthy();
		expect(startInput().value).toBe(toLocalDateTime(iso(3.25 * HOUR)));
		expect(endInput().value).toBe(toLocalDateTime(iso(7 * HOUR)));
	});

	it('shows bookings and measurements per GPU and preselects a free GPU on drag', async () => {
		const multi = { ...lanes[0], gpu_count: 3 };
		const gpu0 = metrics[0].metrics.gpu_util!;
		mount({
			lanes: [multi],
			readings: readings([{ ...metrics[0], gpu_count: 3, gpu_metrics: { 0: { gpu_util: gpu0 }, 2: { gpu_util: { ...gpu0, series: [{ ts: NOW / 1000, value: 0 }] } } } }]),
			reservations: [
				reservation({ can_manage: false, booked_by: 'alice', gpu_count: 3, gpu_indices: [0], starts_at: iso(4 * HOUR), ends_at: iso(6 * HOUR) }),
				reservation({ reservation_id: 'legacy', can_manage: false, booked_by: 'legacy', gpu_count: 3, gpu_indices: null }),
			],
			onregister: (residentId: string, window: ReservationSelection) => openBooking(null, { ...window, residentId }, [], [], [multi]),
		});
		expect(within(laneTrack('gpu-a · GPU 0')).getByText('alice')).toBeTruthy();
		expect(within(laneTrack('gpu-a · GPU 1')).queryByText('alice')).toBeNull();
		for (const index of [0, 1, 2]) expect(within(laneTrack(`gpu-a · GPU ${index}`)).getByText('legacy')).toBeTruthy();
		const summary = (index: number) => laneTrack(`gpu-a · GPU ${index}`).previousElementSibling?.querySelector(`[title="${tm('metric.gpu_util')}"]`)?.textContent;
		expect(summary(0)).toContain('50%');
		expect(summary(1)).toContain('—');
		expect(summary(2)).toContain('0%');
		await drag(scheduleTrack('gpu-a · GPU 1'));
		const dialog = within(screen.getByRole('dialog', { name: t('reserve.title') }));
		expect(dialog.getByRole<HTMLInputElement>('checkbox', { name: 'GPU 1' }).checked).toBe(true);
		expect(dialog.getByRole<HTMLInputElement>('checkbox', { name: 'GPU 0' }).checked).toBe(false);
		expect(dialog.getByText(t('reserve.gpuAdvisory'))).toBeTruthy();
	});

	it('ignores a tap on a GPU lane and preselects that GPU on keyboard activation', async () => {
		const props = mount({ lanes: [{ ...lanes[0], gpu_count: 2 }], reservations: [] });
		const track = scheduleTrack('gpu-a · GPU 1');
		await fireEvent(track, Object.assign(new MouseEvent('pointerdown', { bubbles: true, clientX: 320 }), { pointerType: 'touch', isPrimary: true }));
		await fireEvent(track, Object.assign(new MouseEvent('pointerup', { bubbles: true, clientX: 320 }), { pointerType: 'touch', isPrimary: true }));
		await fireEvent.click(track, { clientX: 320, detail: 1 });
		expect(props.onregister).not.toHaveBeenCalled();
		await fireEvent.click(track, { detail: 0 });
		expect(props.onregister).toHaveBeenLastCalledWith('lane-1', { ...defaultResidentSelection(NOW), gpuIndices: [1] });
	});

	it('opens the default near window without pointing at a time', async () => {
		mount({
			onregister: (residentId: string) => openBooking(null, { ...defaultResidentSelection(NOW), residentId }),
		});
		await fireEvent.click(screen.getByRole('button', { name: t('reserve.title') }));
		expect(screen.getByRole('dialog', { name: t('reserve.title') })).toBeTruthy();
		const start = new Date(startInput().value);
		expect(start.getMinutes() % 5).toBe(0);
		expect(start.getTime()).toBeGreaterThan(NOW);
		expect(new Date(endInput().value).getTime() - start.getTime()).toBe(24 * HOUR);
	});

	it('explains an empty domain instead of drawing an empty grid', () => {
		mount({ lanes: [], readings: new Map(), reservations: [] });
		expect(screen.getByText(t('timeline.empty'))).toBeTruthy();
	});
});

describe('My SSH keys', () => {
	beforeEach(() => {
		mockPost.mockReset();
		mockDelete.mockReset();
	});

	function openKeys() {
		let registry: GpuSshKeyRegistry = { keys: [sshKey], limit: 20 };
		const view = render(GpuSshKeysDialog, { props: {
			registry, keypairs, loading: false, loadFailed: false, onclose: vi.fn(), onreload: vi.fn(),
			onadded: (key) => {
				registry = { ...registry, keys: [...registry.keys, key] };
				void view.rerender({ registry });
			},
			onremoved: (keyId) => {
				registry = { ...registry, keys: registry.keys.filter((key) => key.key_id !== keyId) };
				void view.rerender({ registry });
			},
		} });
		return within(screen.getByRole('dialog', { name: t('keys.title') }));
	}

	it('lists the fingerprint and added time; deletes only after explaining existing reservations are unaffected', async () => {
		mockDelete.mockResolvedValue(sshKey);
		const dialog = openKeys();
		expect(dialog.getByRole('heading', { name: t('keys.openstackTitle') })).toBeTruthy();
		expect(dialog.getByText('research-key')).toBeTruthy();
		const keyText = dialog.getByText(`${sshKey.key_type} ${sshKey.fingerprint}`);
		expect(keyText.closest('li')?.querySelector('time')?.dateTime).toBe(sshKey.created_at);
		expect(dialog.getByText(`· ${sshKey.comment}`)).toBeTruthy();
		expect(dialog.getByRole('status').textContent).toContain(t('keys.count', { count: 1 }));
		expect(dialog.getByRole('status').textContent).toContain(t('keys.limit', { limit: 20 }));
		await fireEvent.click(dialog.getByRole('button', { name: t('keys.removeNamed', { key: sshKey.comment! }) }));
		expect(dialog.getByText(t('keys.confirmRemove', { key: sshKey.comment! }))).toBeTruthy();
		expect(mockDelete).not.toHaveBeenCalled();
		await fireEvent.click(dialog.getByRole('button', { name: t('keys.remove') }));
		expect(mockDelete).toHaveBeenCalledWith(`${registryPath}/${sshKey.key_id}`, 'test-token', 'test-project');
		await waitFor(() => expect(dialog.getByRole('status').textContent).toContain(t('keys.empty')));
	});

	it('validates the pasted line, adds with an optional label, and handles the limit without losing input', async () => {
		const added = { ...sshKey, key_id: 'b'.repeat(64), fingerprint: 'SHA256:example2', comment: 'Notebook' };
		mockPost.mockRejectedValueOnce(new ApiError(409, 'gpu_ssh_key_limit_reached')).mockResolvedValueOnce(added);
		const dialog = openKeys();
		const keyText = dialog.getByRole<HTMLTextAreaElement>('textbox', { name: t('reserve.publicKey') });
		const add = dialog.getByRole('button', { name: t('keys.add') });
		await fireEvent.input(keyText, { target: { value: 'not an OpenSSH public key' } });
		await fireEvent.click(add);
		expect(dialog.getByText(t('reserve.publicKeyInvalid'))).toBeTruthy();
		expect(mockPost).not.toHaveBeenCalled();
		await fireEvent.input(keyText, { target: { value: publicKeyLine } });
		await fireEvent.input(dialog.getByRole('textbox', { name: t('keys.label') }), { target: { value: 'Notebook' } });
		await fireEvent.click(add);
		await dialog.findByText(t('error.gpu_ssh_key_limit_reached'));
		expect(keyText.value).toBe(publicKeyLine);
		expect(mockPost).toHaveBeenCalledWith(registryPath, { public_key: publicKeyLine, comment: 'Notebook' }, 'test-token', 'test-project');
		await fireEvent.click(add);
		expect(await dialog.findByText(`${added.key_type} ${added.fingerprint}`)).toBeTruthy();
		expect(keyText.value).toBe('');
		expect(dialog.getByRole('status').textContent).toContain(t('keys.count', { count: 2 }));
	});
});

describe('Resident booking dialog', () => {
	// The dialog preselects what the last booking used; start every case without one.
	beforeEach(() => localStorage.clear());
	beforeEach(() => {
		mockPost.mockReset();
		mockPut.mockReset();
	});

	it('links the OpenStack key pair automatically and lists extra registered keys in the same picker', async () => {
		mockPost.mockResolvedValue({});
		const { onsaved } = openBooking(null, defaultResidentSelection(NOW + HOUR), [], [sshKey]);
		expect(screen.getByRole<HTMLInputElement>('radio', { name: t('keys.title') }).checked).toBe(true);
		expect(screen.queryByRole('radio', { name: /키페어|key pair/i })).toBeNull();
		expect(screen.getByRole<HTMLOptionElement>('option', { name: 'research-key' }).selected).toBe(true);
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost.mock.calls[0][1]).toMatchObject({ key_name: 'research-key' });
		expect(mockPost.mock.calls[0][1]).not.toHaveProperty('key_id');
		expect(mockPost.mock.calls[0][1]).not.toHaveProperty('gpu_indices');
		expect(screen.queryByRole('checkbox', { name: 'GPU 0' })).toBeNull();
	});

	it('submits multiple checked GPUs and rejects an empty selection', async () => {
		mockPost.mockResolvedValue({});
		const multi = { ...lane('lane-1', 'gpu-a'), gpu_count: 3 };
		const draft = { ...defaultResidentSelection(NOW + HOUR), residentId: multi.resident_id, gpuIndices: [1] };
		const { onsaved } = openBooking(null, draft, [], [], [multi]);
		const gpu = (index: number) => screen.getByRole<HTMLInputElement>('checkbox', { name: `GPU ${index}` });
		await fireEvent.click(gpu(1));
		expect(saveButton().disabled).toBe(true);
		expect(screen.getByText(t('error.gpu_resident_gpu_indices_invalid'))).toBeTruthy();
		await fireEvent.click(gpu(2));
		await fireEvent.click(gpu(0));
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost.mock.calls[0][1]).toMatchObject({ gpu_indices: [0, 2] });
	});

	it('does not offer an instance that the user already books at that time, even on another GPU', () => {
		const multi = { ...lane('lane-1', 'gpu-a'), gpu_count: 2 };
		const draft = { ...defaultResidentSelection(NOW + HOUR), residentId: multi.resident_id, gpuIndices: [1] };
		openBooking(null, draft, [reservation({ gpu_count: 2, gpu_indices: [0], ends_at: iso(6 * HOUR) })], [], [multi]);
		const offered = [...document.querySelector<HTMLSelectElement>('#gpu-resident-lane')!.options].map((option) => option.value).filter(Boolean);
		expect(offered).toEqual([]);
		expect(screen.getByText(t('timeline.noBookableWindow'))).toBeTruthy();
		expect(saveButton().disabled).toBe(true);
	});

	it('sends the registered key ID when an extra key is picked', async () => {
		mockPost.mockResolvedValue({});
		const { onsaved } = openBooking(null, defaultResidentSelection(NOW + HOUR), [], [sshKey]);
		await fireEvent.change(screen.getByRole('combobox', { name: t('reserve.sshKeyField') }), { target: { value: `reg:${sshKey.key_id}` } });
		await fireEvent.input(screen.getByRole('textbox', { name: t('reserve.note') }), { target: { value: '  Training run  ' } });
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost.mock.calls[0][1]).toMatchObject({ key_id: sshKey.key_id, note: 'Training run' });
		expect(mockPost.mock.calls[0][1]).not.toHaveProperty('key_name');
		expect(mockPost.mock.calls[0][1]).not.toHaveProperty('ssh_public_key');
	});

	it('waits for a saved key and sends only its ID when pasting with save enabled', async () => {
		const { promise, resolve } = Promise.withResolvers<GpuSshKey>();
		mockPost.mockReturnValueOnce(promise).mockResolvedValueOnce({});
		const { onsaved, onkeyregistered } = openBooking(null, defaultResidentSelection(NOW + HOUR));
		await fireEvent.click(screen.getByRole('radio', { name: t('reserve.pastedKey') }));
		expect(screen.getByRole<HTMLInputElement>('checkbox', { name: t('keys.savePasted') }).checked).toBe(true);
		await fireEvent.input(screen.getByRole('textbox', { name: t('reserve.publicKey') }), { target: { value: publicKeyLine } });
		await fireEvent.click(saveButton());
		expect(mockPost.mock.calls).toEqual([[registryPath, { public_key: publicKeyLine }, 'test-token', 'test-project']]);
		resolve(sshKey);
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(onkeyregistered).toHaveBeenCalledWith(sshKey);
		expect(mockPost.mock.calls[1][0]).toBe(residentPath);
		expect(mockPost.mock.calls[1][1]).toMatchObject({ key_id: sshKey.key_id });
		expect(mockPost.mock.calls[1][1]).not.toHaveProperty('ssh_public_key');
	});

	it('keeps the booking unsaved after a registry failure unless the user explicitly opts out of saving the key', async () => {
		mockPost.mockRejectedValueOnce(new ApiError(409, 'gpu_ssh_key_limit_reached')).mockResolvedValueOnce({});
		const { onsaved } = openBooking(null, defaultResidentSelection(NOW + HOUR));
		await fireEvent.click(screen.getByRole('radio', { name: t('reserve.pastedKey') }));
		await fireEvent.input(screen.getByRole('textbox', { name: t('reserve.publicKey') }), { target: { value: publicKeyLine } });
		await fireEvent.click(saveButton());
		await screen.findByText(t('error.gpu_ssh_key_limit_reached'));
		expect(mockPost).toHaveBeenCalledTimes(1);
		expect(onsaved).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('checkbox', { name: t('keys.savePasted') }));
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost.mock.calls[1][0]).toBe(residentPath);
		expect(mockPost.mock.calls[1][1]).toMatchObject({ ssh_public_key: publicKeyLine });
	});

	it('prepares quick durations up to the backend limit and rejects a longer manual window', async () => {
		const draft = defaultResidentSelection(NOW);
		openBooking(null, draft);
		const maxHours = MAX_RESERVATION_MS / HOUR;
		const quick = within(screen.getByRole('group', { name: t('reserve.quickDuration') }));
		await fireEvent.click(quick.getByRole('button', { name: t('reserve.maxDays') }));
		expect(Date.parse(fromLocalDateTime(endInput().value)!) - Date.parse(fromLocalDateTime(startInput().value)!)).toBe(MAX_RESERVATION_MS);
		expect(saveButton().disabled).toBe(false);
		await fireEvent.input(endInput(), { target: { value: toLocalDateTime(new Date(draft.start + MAX_RESERVATION_MS + HOUR).toISOString()) } });
		expect(screen.getByText(t('reserve.maxDuration', { hours: maxHours }))).toBeTruthy();
		expect(saveButton().disabled).toBe(true);
		await fireEvent.input(endInput(), { target: { value: startInput().value } });
		expect(screen.getByText(t('reserve.endAfterStart'))).toBeTruthy();
		expect(saveButton().disabled).toBe(true);
	});

	it('retries an unchanged booking with the same reservation ID and idempotency key', async () => {
		mockPost.mockRejectedValueOnce(new ApiError(503, 'gpu_reservation_storage_unavailable')).mockResolvedValueOnce({});
		const { onsaved } = openBooking(null, { ...defaultResidentSelection(NOW + HOUR), residentId: 'lane-2' });
		await fireEvent.click(saveButton());
		await screen.findByText(t('error.gpu_reservation_storage_unavailable'));
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		const [path, body, token, project, options] = mockPost.mock.calls[0];
		expect(path).toBe('/api/v1/gpu-reservations/resident');
		expect(body.reservation_id).toMatch(/^[a-f0-9-]{36}$/);
		expect(options).toEqual({ idempotencyKey: body.reservation_id });
		expect(mockPost.mock.calls[1]).toEqual([path, body, token, project, options]);
	});

	it('allows a future owner to edit or cancel and saves against the opened revision', async () => {
		mockPut.mockResolvedValue({});
		const editing = reservation({ status: 'scheduled', starts_at: iso(2 * HOUR), ends_at: iso(3 * HOUR), instance_id: null, note: 'Paper experiment' });
		const { onsaved } = openBooking(editing, undefined, [editing]);
		expect(screen.getByRole('dialog', { name: t('reserve.editTitle') })).toBeTruthy();
		expect(startInput().disabled).toBe(false);
		expect(endInput().disabled).toBe(false);
		expect(screen.getByRole('button', { name: t('reserve.cancelBooking') })).toBeTruthy();
		expect(screen.queryByRole('button', { name: t('reserve.finishNow') })).toBeNull();
		const noteInput = screen.getByRole<HTMLInputElement>('textbox', { name: t('reserve.note') });
		expect(noteInput.value).toBe('Paper experiment');
		await fireEvent.input(noteInput, { target: { value: '  Updated experiment  ' } });
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPut).toHaveBeenCalledWith(`/api/v1/gpu-reservations/resident/${editing.reservation_id}`, {
			revision: editing.revision, starts_at: editing.starts_at, ends_at: editing.ends_at, key_name: 'research-key', note: 'Updated experiment',
		}, 'test-token', 'test-project');
	});

	it('locks a running reservation and finishes it only after confirmation', async () => {
		mockPost.mockResolvedValue({});
		const editing = reservation();
		const { onsaved } = openBooking(editing);
		expect(startInput().disabled).toBe(true);
		expect(endInput().disabled).toBe(true);
		expect(screen.getByRole<HTMLInputElement>('textbox', { name: t('reserve.note') }).disabled).toBe(true);
		expect(screen.queryByRole('button', { name: t('reserve.save') })).toBeNull();
		expect(screen.queryByRole('button', { name: t('reserve.cancelBooking') })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('reserve.finishNow') }));
		expect(mockPost).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: tc('actions.confirm') }));
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost).toHaveBeenCalledWith(`/api/v1/gpu-reservations/${editing.reservation_id}/finish`, {}, 'test-token', 'test-project');
	});

	// Regression: seen from another project (or on an external server) the API reports no instance_id.
	it.each(['active', 'starting'] as const)('ends an own %s booking whose instance ID the API leaves out', async (status) => {
		mockPost.mockResolvedValue({});
		const editing = reservation({ status, instance_id: null });
		const { onsaved } = openBooking(editing);
		expect(screen.queryByText(t('reserve.readOnly'))).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('reserve.finishNow') }));
		expect(mockPost).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: tc('actions.confirm') }));
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(mockPost).toHaveBeenCalledWith(`/api/v1/gpu-reservations/${editing.reservation_id}/finish`, {}, 'test-token', 'test-project');
	});

	const draft = () => ({ residentId: 'lane-1', start: NOW + HOUR, end: NOW + 2 * HOUR });
	const choiceKey = () => `afterglow:gpu-key-choice:${get(auth).userId}`;
	const checkedSource = () => document.querySelector<HTMLInputElement>('input[name="gpu-resident-key-source"]:checked')!.parentElement!.textContent!.trim();

	it('preselects the method, saved key and GitHub name of the last booking', () => {
		localStorage.setItem(choiceKey(), JSON.stringify({ source: 'mine', key: `reg:${sshKey.key_id}`, githubUsername: 'OctoCat' }));
		openBooking(null, draft(), [], [sshKey]);
		expect(checkedSource()).toBe(t('keys.title'));
		expect(document.querySelector<HTMLSelectElement>('#gpu-resident-key-id')!.value).toBe(`reg:${sshKey.key_id}`);
	});

	it('falls back when the remembered key is gone', () => {
		localStorage.setItem(choiceKey(), JSON.stringify({ source: 'mine', key: 'reg:gone' }));
		openBooking(null, draft());
		expect(document.querySelector<HTMLSelectElement>('#gpu-resident-key-id')!.value).toBe('kp:research-key');
	});

	it('fills in the remembered GitHub user', () => {
		localStorage.setItem(choiceKey(), JSON.stringify({ source: 'github', githubUsername: 'OctoCat' }));
		openBooking(null, draft());
		expect(document.querySelector<HTMLInputElement>('#gpu-resident-github')!.value).toBe('OctoCat');
	});

	it('remembers the choice only after the booking was saved, without any key text', async () => {
		mockPost.mockRejectedValueOnce(new Error('refused')).mockResolvedValue({});
		const { onsaved } = openBooking(null, draft());
		await fireEvent.click(saveButton());
		await waitFor(() => expect(mockPost).toHaveBeenCalledTimes(1));
		expect(localStorage.getItem(choiceKey())).toBeNull();
		await waitFor(() => expect(saveButton().disabled).toBe(false));
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(JSON.parse(localStorage.getItem(choiceKey())!)).toEqual({ source: 'mine', key: 'kp:research-key' });
	});

	it('makes an ended reservation read-only even before the next worker update', () => {
		openBooking(reservation({ ends_at: iso(-60_000) }));
		expect(startInput().disabled).toBe(true);
		expect(endInput().disabled).toBe(true);
		expect(screen.queryByRole('button', { name: t('reserve.finishNow') })).toBeNull();
		expect(screen.queryByRole('button', { name: t('reserve.cancelBooking') })).toBeNull();
		expect(screen.queryByRole('button', { name: t('reserve.save') })).toBeNull();
		expect(screen.getByText(t('access.phaseEnded'))).toBeTruthy();
	});

	it('shows no owner access block or mutations on someone else’s reservation, but names who booked it', () => {
		openBooking(reservation({ can_manage: false, revision: null, booked_by: 'lab-user' }));
		expect(document.querySelector<HTMLInputElement>('#gpu-resident-username')?.value).toBe('lab-user');
		expect(startInput().disabled).toBe(true);
		expect(screen.queryByRole('heading', { name: t('access.title') })).toBeNull();
		expect(screen.queryByText('203.0.113.7')).toBeNull();
		expect(screen.queryByRole('button', { name: t('reserve.finishNow') })).toBeNull();
	});

	it('offers volumes only in an own booking that has not ended', async () => {
		const title = tResident('loans.title');
		for (const [over, shown] of [
			[{}, true], [{ starts_at: iso(HOUR), status: 'scheduled' }, true], [{ can_manage: false, access: null }, false], [{ status: 'completed', ends_at: iso(-60_000) }, false],
		] as const) {
			const { unmount } = openBooking(reservation(over));
			expect(Boolean(screen.queryByRole('heading', { name: title })), JSON.stringify(over)).toBe(shown);
			unmount();
		}
	});

	it('gives a copy command for a server outside the cloud, where nothing can be attached', () => {
		mockGet.mockClear();
		openBooking(reservation({ access: { user: 'alice', host: '203.0.113.7', command: 'ssh -p 2222 alice@203.0.113.7' } }), undefined, [], [],
			[{ ...lane('lane-1', 'outside'), management: 'external', capabilities: { volumes: false } }]);
		expect(screen.getByText(tResident('loans.external'))).toBeTruthy();
		expect(screen.getByText("rsync -avP -e 'ssh -p 2222' ./data/ alice@203.0.113.7:data/")).toBeTruthy();
		expect(mockGet.mock.calls.filter(([path]) => path.includes('volumes'))).toEqual([]);
	});

	it('copies the external SSH address and account inside the modal without a secure clipboard', async () => {
		vi.stubGlobal('isSecureContext', false);
		const copied: string[] = [];
		const execCommand = vi.fn((_command: string) => {
			const selected = document.querySelector<HTMLTextAreaElement>('[role="dialog"] textarea')!;
			expect(selected.selectionEnd).toBe(selected.value.length);
			copied.push(selected.value);
			return true;
		});
		const original = Object.getOwnPropertyDescriptor(document, 'execCommand');
		Object.defineProperty(document, 'execCommand', { configurable: true, value: execCommand });
		try {
			openBooking(reservation());
			const dialog = within(screen.getByRole('dialog', { name: t('reserve.editTitle') }));
			expect(dialog.getByText(t('access.phaseActive'))).toBeTruthy();
			expect(dialog.getByText(t('access.externalIp')).nextElementSibling?.textContent).toBe('203.0.113.7');
			expect(dialog.getByText(t('access.internalIp')).nextElementSibling?.textContent).toBe(t('access.notReported'));
			expect(dialog.getByText(t('access.registeredKey'))).toBeTruthy();
			await fireEvent.click(dialog.getByRole('button', { name: t('access.copyAccount') }));
			await fireEvent.click(dialog.getByRole('button', { name: t('access.copy') }));
			expect(execCommand.mock.calls).toEqual([['copy'], ['copy']]);
			expect(copied).toEqual(['alice', 'ssh alice@203.0.113.7']);
			expect(dialog.getByRole('status').textContent).toContain(t('access.copied'));
			expect(document.querySelector('[role="dialog"] textarea')).toBeNull();
		} finally {
			if (original) Object.defineProperty(document, 'execCommand', original);
			else Reflect.deleteProperty(document, 'execCommand');
			vi.unstubAllGlobals();
		}
	});
});

describe('GpuAccessPanel', () => {
	it('shows a recent bypass without using the clipboard status region', () => {
		const now = Date.parse(reservation().starts_at) + 1000;
		render(GpuAccessPanel, { props: { reservation: reservation({ gpu_device_limit: {
			state: 'not_enforced', reason: 'bypass', ways: ['docker', 'sudo'], observed_at: new Date(now).toISOString(),
		} }), statusLabel: (status: string) => status, now } });
		expect(screen.getByText('(docker, sudo)')).toBeTruthy();
		expect(screen.getAllByRole('status')).toHaveLength(1);
	});

	it('shows the resource limits the server confirmed, and not those of an old answer', () => {
		const now = Date.parse(reservation().starts_at) + 1000;
		const limit = { state: 'enforced' as const, reason: null, ways: [], cpu_percent: 800, memory_mib: 65536, tasks: null,
			observed_at: new Date(now).toISOString() };
		const show = (resource_limit: typeof limit) => render(GpuAccessPanel, {
			props: { reservation: reservation({ resource_limit }), statusLabel: (status: string) => status, now },
		});
		const values = tResident('resourceLimit.values', { cpu: '8', memory: '64 GiB', tasks: tResident('resourceLimit.unlimited') });
		const view = show(limit);
		expect(screen.getByText(values)).toBeTruthy();
		view.unmount();
		show({ ...limit, observed_at: new Date(now - 301_000).toISOString() });
		expect(screen.queryByText(values)).toBeNull();
		expect(screen.getByText(tResident('resourceLimit.unknown'))).toBeTruthy();
	});

	const writeText = vi.fn();
	beforeEach(() => {
		writeText.mockReset();
		vi.stubGlobal('isSecureContext', true);
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
	});
	afterEach(() => {
		vi.unstubAllGlobals();
		Reflect.deleteProperty(navigator, 'clipboard');
	});

	it('keeps only command, account, external IP and port in view and folds the rest away', () => {
		const booking = reservation();
		booking.access = { user: 'alice', host: '203.0.113.7', internal_ip: '10.0.0.7', command: 'ssh -p 2222 alice@203.0.113.7' };
		render(GpuAccessPanel, { props: { reservation: booking, statusLabel: label, embedded: true, instanceName: 'gpu-a' } });
		const details = screen.getByText(t('access.more')).closest('details')!;
		expect(details.open).toBe(false);
		const visible = Array.from(document.querySelectorAll('dt')).filter((term) => !details.contains(term)).map((term) => term.textContent);
		expect(visible).toEqual([t('access.command'), t('access.account'), t('access.externalIp'), t('access.port')]);
		expect(screen.getByText(t('access.port')).nextElementSibling?.textContent?.trim()).toBe('2222');
		for (const folded of [t('access.internalIp'), t('access.accountHelp')]) expect(details.contains(screen.getByText(folded))).toBe(true);
	});

	it('gives the owner a ready-to-run SSH command and confirms the copy', async () => {
		writeText.mockResolvedValue(undefined);
		render(GpuAccessPanel, { props: { reservation: reservation(), statusLabel: label } });
		expect(screen.getByText('ssh alice@203.0.113.7')).toBeTruthy();
		expect(screen.getByText(`${t('access.active')} ${t('reserve.residentRules')}`)).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: t('access.copy') }));
		expect(writeText).toHaveBeenCalledWith('ssh alice@203.0.113.7');
		await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('access.copied')));
	});

	it.each([
		{ internalIp: '10.0.0.7', expected: '10.0.0.7' },
		{ internalIp: null, expected: t('access.notReported') },
	])('shows the NIC address or its fallback ($internalIp)', ({ internalIp, expected }) => {
		const booking = reservation();
		booking.access = { ...booking.access!, internal_ip: internalIp };
		render(GpuAccessPanel, { props: { reservation: booking, statusLabel: label, embedded: true } });
		expect(screen.getByText(t('access.internalIp')).nextElementSibling?.textContent?.trim()).toBe(expected);
	});

	it.each([
		['gpu_resident_resizing', 'resize.bookingWorking'],
		['gpu_resident_resize_attention', 'resize.bookingAttention'],
	] as const)('explains that the instance is being changed (%s)', (last_error_code, key) => {
		render(GpuAccessPanel, { props: { reservation: reservation({ last_error_code }), statusLabel: label } });
		expect(screen.getByText(tResident(key))).toBeTruthy();
	});

	it.each([
		['resident', 'access.residentEnded'],
		['on_demand', 'access.ended'],
	] as const)('tells the owner what happens to running programs after a %s booking', (mode, key) => {
		render(GpuAccessPanel, { props: { reservation: reservation({ mode, status: 'completed' }), statusLabel: label } });
		expect(screen.getByText(t(key))).toBeTruthy();
		expect(screen.queryByText(t('reserve.residentRules'), { exact: false })).toBeNull();
	});

	it('tells the owner to copy by hand when the clipboard is refused', async () => {
		writeText.mockRejectedValue(new Error('denied'));
		render(GpuAccessPanel, { props: { reservation: reservation(), statusLabel: label } });
		await fireEvent.click(screen.getByRole('button', { name: t('access.copy') }));
		await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('access.copyFailed')));
	});

	it('explains an upcoming grant and does not claim a connection when the host is unavailable', () => {
		render(GpuAccessPanel, {
			props: { reservation: reservation({ status: 'scheduled', starts_at: iso(HOUR), ends_at: iso(3 * HOUR), access: null }), statusLabel: label },
		});
		expect(screen.getByText(t('access.phaseScheduled'))).toBeTruthy();
		expect(screen.getByText(`${t('access.scheduled')} ${t('reserve.residentRules')}`)).toBeTruthy();
		expect(screen.getByText(t('access.noHost'))).toBeTruthy();
	});
});

describe('GpuModeSettings', () => {
	beforeEach(() => {
		mockPut.mockReset();
	});

	it('lets a manager switch mode and sends only the chosen mode', async () => {
		mockPut.mockResolvedValue({ mode: 'resident' });
		const onchanged = vi.fn();
		render(GpuModeSettings, { props: { mode: 'on_demand', onchanged } });
		const apply = screen.getByRole('button', { name: t('mode.apply') }) as HTMLButtonElement;
		expect(apply.disabled).toBe(true);
		await fireEvent.click(screen.getByRole('radio', { name: new RegExp('^' + t('mode.resident.name')) }));
		expect(apply.disabled).toBe(false);
		await fireEvent.click(apply);
		await waitFor(() => expect(onchanged).toHaveBeenCalled());
		expect(mockPut).toHaveBeenCalledWith('/api/v1/gpu-reservations/settings', { mode: 'resident' }, 'test-token', 'test-project');
	});

	it('shows a localized reason when the server refuses the switch and keeps the current mode', async () => {
		mockPut.mockImplementation(async () => {
			throw new ApiError(409, 'gpu_reservation_mode_has_open_reservations');
		});
		const onchanged = vi.fn();
		render(GpuModeSettings, { props: { mode: 'resident', onchanged } });
		await fireEvent.click(screen.getByRole('radio', { name: new RegExp('^' + t('mode.onDemand.name')) }));
		await fireEvent.click(screen.getByRole('button', { name: t('mode.apply') }));
		await waitFor(() => expect(screen.getByRole('alert').textContent).toContain(t('error.gpu_reservation_mode_has_open_reservations')));
		expect(onchanged).not.toHaveBeenCalled();
		expect(document.body.textContent).not.toContain('gpu_reservation_mode_has_open');
	});
});
