import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import type { GpuReservation, ResidentInstance, ResidentLaneMetrics } from '$lib/types/gpuReservation';

vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));

const { mockPut } = vi.hoisted(() => ({ mockPut: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { put: mockPut },
	ApiError: class ApiError extends Error {},
}));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'test-token', projectId: 'test-project', userId: 'test-user' }),
	canWrite: writable(true),
}));

import GpuAccessPanel from '../GpuAccessPanel.svelte';
import GpuModeSettings from '../GpuModeSettings.svelte';
import GpuResidentTimeline from '../GpuResidentTimeline.svelte';

const NOW = Date.now();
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

	function mount(extra: Record<string, unknown> = {}) {
		const props = {
			lanes,
			metrics,
			reservations: [
				reservation(),
				reservation({ reservation_id: 'res-other', can_manage: false, access: null, starts_at: iso(4 * HOUR), ends_at: iso(6 * HOUR), status: 'reserved' }),
				reservation({ reservation_id: 'res-cancelled', status: 'cancelled' }),
				reservation({ reservation_id: 'res-far', starts_at: iso(30 * 24 * HOUR), ends_at: iso(30 * 24 * HOUR + HOUR), status: 'scheduled' }),
			],
			range: '3d' as const,
			now: NOW,
			selectedId: null,
			statusLabel: label,
			onrange: vi.fn(),
			onselect: vi.fn(),
			...extra,
		};
		render(GpuResidentTimeline, { props });
		return props;
	}

	it('draws only live reservations inside the window and distinguishes mine from others', () => {
		mount();
		const drawn = blocks();
		expect(drawn).toHaveLength(2);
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

	it('shows the latest measured value and never invents numbers for a lane without data', () => {
		mount();
		const first = laneTrack('gpu-a');
		const second = laneTrack('gpu-b');
		expect(first.previousElementSibling?.textContent).toContain('50%');
		expect(within(first).queryByText(t('timeline.noMetrics'))).toBeNull();
		expect(within(second).getByText(t('timeline.noMetrics'))).toBeTruthy();
		expect(second.previousElementSibling?.textContent).toContain('—');
		expect(second.previousElementSibling?.textContent).not.toMatch(/\d%/);
	});

	it('keeps the schedule visible and warns when measurements failed to load', () => {
		mount({ metrics: [], metricsError: true });
		expect(screen.getByText(t('timeline.metricsError'))).toBeTruthy();
		expect(blocks()).toHaveLength(2);
	});

	it('changes the visible range from the toggle', async () => {
		const props = mount();
		await fireEvent.click(screen.getByRole('button', { name: t('timeline.rangeWeek') }));
		expect(props.onrange).toHaveBeenCalledWith('1w');
	});

	it('explains an empty domain instead of drawing an empty grid', () => {
		mount({ lanes: [], metrics: [], reservations: [] });
		expect(screen.getByText(t('timeline.empty'))).toBeTruthy();
	});
});

describe('GpuAccessPanel', () => {
	const writeText = vi.fn();
	beforeEach(() => {
		writeText.mockReset();
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
	});

	it('gives the owner a ready-to-run SSH command and confirms the copy', async () => {
		writeText.mockResolvedValue(undefined);
		render(GpuAccessPanel, { props: { reservation: reservation(), laneName: 'gpu-a', statusLabel: label, onclose: vi.fn() } });
		expect(screen.getByText('ssh alice@203.0.113.7')).toBeTruthy();
		expect(screen.getByText(t('access.active'))).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: t('access.copy') }));
		expect(writeText).toHaveBeenCalledWith('ssh alice@203.0.113.7');
		await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('access.copied')));
	});

	it('tells the owner to copy by hand when the clipboard is refused', async () => {
		writeText.mockImplementation(async () => {
			throw new Error('denied');
		});
		render(GpuAccessPanel, { props: { reservation: reservation(), statusLabel: label, onclose: vi.fn() } });
		await fireEvent.click(screen.getByRole('button', { name: t('access.copy') }));
		await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('access.copyFailed')));
	});

	it('shows nobody else the command, account or address', () => {
		render(GpuAccessPanel, {
			props: { reservation: reservation({ can_manage: false, access: null, status: 'reserved' }), statusLabel: label, onclose: vi.fn() },
		});
		expect(screen.getByText(t('access.otherUser'))).toBeTruthy();
		expect(document.body.textContent).not.toContain('203.0.113.7');
		expect(screen.queryByRole('button', { name: t('access.copy') })).toBeNull();
	});

	it('explains the upcoming grant before the reservation starts and the ended state after it', () => {
		const upcoming = render(GpuAccessPanel, {
			props: { reservation: reservation({ status: 'scheduled', starts_at: iso(HOUR), ends_at: iso(3 * HOUR) }), statusLabel: label, onclose: vi.fn() },
		});
		expect(screen.getByText(t('access.scheduled'))).toBeTruthy();
		upcoming.unmount();
		render(GpuAccessPanel, {
			props: { reservation: reservation({ status: 'completed', ends_at: iso(-60_000) }), statusLabel: label, onclose: vi.fn() },
		});
		expect(screen.getByText(t('access.ended'))).toBeTruthy();
	});

	it('does not claim a connection when the floating IP is not ready', () => {
		render(GpuAccessPanel, {
			props: { reservation: reservation({ mode: 'on_demand', status: 'waiting_capacity', access: null }), statusLabel: label, onclose: vi.fn() },
		});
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
