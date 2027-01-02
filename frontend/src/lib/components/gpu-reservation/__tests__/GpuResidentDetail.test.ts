import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { t as tc } from '$lib/i18n/ns/common';
import { t as tl } from '$lib/i18n/ns/gpu-leave';
import { t as to } from '$lib/i18n/ns/gpu-operations';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as ti } from '$lib/i18n/ns/instance';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { auth, authReady } from '$lib/stores/auth';
import type { GpuReservation, ResidentInstance } from '$lib/types/gpuReservation';
import Detail from '../../../../routes/dashboard/compute/gpu-reservations/resident/[id]/+page.svelte';
import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn(), params: { id: 'resident-one' } }));
vi.mock('$app/state', async () => (await import('../../../../__mocks__/sveltekit/store-page.svelte')).storePage(() => ({
	page: {
		subscribe(run: (value: { params: typeof mocks.params }) => void) {
			run({ params: mocks.params });
			return () => {};
		},
	},
})));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, put: mocks.put, post: mocks.post } }));

const initialAuth = get(auth);
const settingsPath = '/api/v1/gpu-reservations/settings';
const base = '/api/v1/gpu-reservations/resident-instances';
const now = Date.parse('2026-12-06T10:00:00Z');
const resident: ResidentInstance = {
	resident_id: 'resident-one', name: 'Lab station', project_id: 'alpha', instance_id: 'server-one',
	gpu_profile: 'H100', gpu_count: 2, status: 'error', ready: false, flavor_id: 'gpu-alpha',
	guest_tools: { state: 'checksum', retry_at: 1800000000 },
	image_id: 'image-alpha', network_id: 'net-alpha', boot_volume_size_gb: 128,
	floating_ip: '203.0.113.4', last_error_code: 'gpu_resident_instance_missing',
};
const booking: GpuReservation = {
	reservation_id: 'booking-now', resident_id: resident.resident_id, mode: 'resident', gpu_profile: 'H100',
	gpu_count: 2, gpu_indices: [1], starts_at: '2026-12-06T09:00:00Z', ends_at: '2026-12-06T11:00:00Z',
	status: 'active', booked_by: 'researcher-one', note: 'Train the model', revision: null,
	instance_id: null, instance_request: null, last_error_code: null, running_after_end: false,
	can_manage: false, access: null,
};

beforeEach(() => {
	mocks.params.id = 'resident-one';
	mocks.put.mockReset().mockResolvedValue({});
	mocks.post.mockReset();
	vi.spyOn(Date, 'now').mockReturnValue(now);
	auth.set({ ...initialAuth, token: 'access', userId: 'manager', sessionId: 'test', projectId: 'alpha', projectName: 'Research', availableProjects: [{ id: 'alpha', name: 'Research' }] });
	authReady.set(true);
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		if (path === settingsPath) return { mode: 'resident', can_manage: true, resident_instances: [resident] };
		if (path === '/api/v1/flavors') return [{ id: 'gpu-alpha', vcpus: 8, ram: 16384, disk: 0 }];
		if (path === '/api/v1/images') return [{ id: 'image-alpha', name: 'Lab Linux' }];
		if (path === '/api/v1/networks') return [{ id: 'net-alpha', name: 'Lab network' }];
		if (path.startsWith('/api/v1/gpu-reservations?')) {
			const query = new URL(path, 'http://localhost').searchParams;
			if (query.has('cursor')) return { items: [{
				...booking, reservation_id: 'booking-next', booked_by: 'researcher-two', status: 'scheduled',
				starts_at: '2026-12-06T11:00:00Z', ends_at: '2026-12-06T12:00:00Z', note: null,
			}], next_cursor: null };
			return { items: [booking,
				{ ...booking, reservation_id: 'booking-other', resident_id: 'resident-two', booked_by: 'other-resident' },
				{ ...booking, reservation_id: 'booking-old', ends_at: booking.starts_at, booked_by: 'past-booker' },
				{ ...booking, reservation_id: 'booking-cancelled', status: 'cancelled', booked_by: 'cancelled-booker' },
			], next_cursor: 'next' };
		}
		throw new Error(`Unexpected path: ${path}`);
	});
});
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); vi.restoreAllMocks(); });

it('shows exact project metadata and current and upcoming bookings across cursors', async () => {
	render(Detail);
	await screen.findByRole('heading', { name: 'Lab station' });
	for (const text of ['Research', 'H100 × 2', 'Lab Linux', 'Lab network', '203.0.113.4', to('reason.missing'), tr('resident.status.error'), t('row.disk', { value: '128' })]) {
		expect(screen.getByText(text)).toBeTruthy();
	}
	expect(screen.getAllByText('GPU 1')).toHaveLength(2);
	expect(screen.getByText(`${t('row.cpu', { value: '8' })} · ${t('row.ram', { value: '16' })}`)).toBeTruthy();
	expect(screen.getByRole('link', { name: t('detail.back') }).getAttribute('href')).toBe('/dashboard/compute/gpu-reservations');
	expect(screen.getByRole('link', { name: t('detail.instance') }).getAttribute('href')).toBe('/dashboard/compute/instances/server-one');
	const bookings = within(screen.getByRole('region', { name: t('detail.bookings') }));
	for (const text of ['researcher-one', 'researcher-two', 'Train the model', ti('gpuReservation.status.active'), ti('gpuReservation.status.scheduled')]) {
		expect(bookings.getByText(text)).toBeTruthy();
	}
	for (const text of ['other-resident', 'past-booker', 'cancelled-booker']) expect(bookings.queryByText(text)).toBeNull();
	const formattedStart = new Intl.DateTimeFormat(intlLocale(), {
		year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}).format(new Date(booking.starts_at));
	expect(bookings.getByText(formattedStart).getAttribute('datetime')).toBe(booking.starts_at);
	expect(mocks.get.mock.calls.map(([path]) => path)).toContain(`/api/v1/gpu-reservations?${new URLSearchParams({
		from: '2026-11-29T10:00:00.000Z', resident_id: 'resident-one', to: '2026-12-20T10:00:00.000Z',
		include_session_end_reports: 'true', cursor: 'next',
	})}`);
});

const ended: GpuReservation = {
	...booking, reservation_id: 'booking-ended', booked_by: 'ended-booker', status: 'completed',
	starts_at: '2026-12-06T07:00:00Z', ends_at: '2026-12-06T08:00:00Z', session_end_status: 'checking',
	session_end_report: {
		clean: false, found: [{ pid: 41, name: 'train' }], cleared: [], remaining: [{ pid: 42, name: 'holder' }],
		remaining_count: 1, issues: ['booked_gpu_busy'], observed_at: '2026-12-06T08:00:10Z',
	},
};

it.each([true, false])('shows the session end report only to a manager: %s', async (manager) => {
	mocks.get.mockImplementation(async (path: string) => {
		if (path === settingsPath) return { mode: 'resident', can_manage: manager, resident_instances: [{ ...resident, project_id: 'beta' }] };
		if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [ended], next_cursor: null };
		throw new Error(`Unexpected path: ${path}`);
	});
	render(Detail);
	await screen.findByRole('heading', { name: 'Lab station' });
	if (manager) {
		expect(await screen.findByText(tr('sessionEnd.checking'))).toBeTruthy();
		for (const text of [tr('sessionEnd.report'), tr('sessionEnd.booked_gpu_busy'), 'train (41)', 'holder (42)']) {
			expect(screen.getByText(text)).toBeTruthy();
		}
	} else {
		expect(await screen.findByText(t('detail.emptyBookings'))).toBeTruthy();
		expect(screen.queryByText('holder (42)')).toBeNull();
		const paths = mocks.get.mock.calls.map(([path]) => String(path));
		expect(paths.some((path) => path.includes('include_session_end_reports'))).toBe(false);
	}
});

it('shows linked metadata and translates the management error before readiness', async () => {
	mocks.get.mockImplementationOnce(async () => ({
		mode: 'resident', can_manage: true, resident_instances: [{
			...resident, status: 'starting', management: 'linked', instance_name: 'Existing GPU',
			ssh_user: 'agm_1a2b3c4d5e', last_error_code: 'gpu_resident_host_key_mismatch',
		}],
	}));
	render(Detail);
	expect(await screen.findByText(to('origin.linked'))).toBeTruthy();
	expect(screen.getByText(tr('resident.status.starting'))).toBeTruthy();
	expect(screen.getByText('Existing GPU')).toBeTruthy();
	expect(screen.getByText('agm_1a2b3c4d5e')).toBeTruthy();
	expect(screen.getByText(tr('error.gpu_resident_host_key_mismatch'))).toBeTruthy();
	expect(screen.queryByText('gpu_resident_host_key_mismatch')).toBeNull();
});

it('shows foreign project identity and raw identifiers without loading its catalog', async () => {
	auth.update(value => ({ ...value, projectId: 'beta', projectName: 'Rendering' }));
	authReady.set(true);
	render(Detail);
	expect(await screen.findByText(t('detail.projectMismatch', { project: 'Research' }))).toBeTruthy();
	expect(screen.queryByRole('link', { name: t('detail.instance') })).toBeNull();
	for (const id of ['image-alpha', 'net-alpha', 'gpu-alpha']) expect(screen.getByText(id)).toBeTruthy();
	for (const path of ['/api/v1/images', '/api/v1/networks', '/api/v1/flavors']) {
		expect(mocks.get.mock.calls.some(([url]) => url === path)).toBe(false);
	}
});

it('shows reader-safe metadata and an empty booking state', async () => {
	mocks.get.mockImplementation(async (path: string) => {
		if (path === settingsPath) return { mode: 'resident', can_manage: false, resident_instances: [{
			resident_id: resident.resident_id, name: resident.name, gpu_profile: resident.gpu_profile,
			gpu_count: resident.gpu_count, status: 'ready', ready: true,
		}] };
		if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [], next_cursor: null };
		throw new Error(`Unexpected path: ${path}`);
	});
	render(Detail);
	expect(await screen.findByText(t('detail.emptyBookings'))).toBeTruthy();
	expect(screen.getByText('H100 × 2')).toBeTruthy();
	expect(screen.queryByRole('link', { name: t('detail.instance') })).toBeNull();
	for (const label of [t('column.project'), t('column.spec'), t('column.image'), t('column.network'), tr('resident.floatingIp'), t('management.error'), t('management.sshUser')]) {
		expect(screen.queryByText(label)).toBeNull();
	}
});

it('shows not found for an unknown resident without reading reservations', async () => {
	mocks.params.id = 'missing';
	render(Detail);
	expect(await screen.findByText(t('detail.notFound'))).toBeTruthy();
	// A manager may still be looking for the result of a disconnection.
	expect(mocks.get.mock.calls.map(([path]) => path)).toEqual([settingsPath, `${base}/missing/disconnect/status`]);
});

it('shows a manager how the management of a resident that is gone ended', async () => {
	mocks.params.id = 'gone';
	const read = mocks.get.getMockImplementation()!;
	mocks.get.mockImplementation(async (path: string) => path === `${base}/gone/disconnect/status`
		? { state: 'done', error_code: null, name: 'Lab station', step: null, abandoned: false, report: null } : read(path));
	render(Detail);
	expect(await screen.findByText(tl('result.done', { name: 'Lab station' }))).toBeTruthy();
});

it('puts the actions of an instance away while its management ends', async () => {
	const read = mocks.get.getMockImplementation()!;
	const leaving = { ...resident, management: 'managed', status: 'disconnecting', last_error_code: null, disconnect: { step: 'clean', requested_at: '2026-12-06T09:59:00Z', delete_homes: false, abandoned: false, report: null } };
	mocks.get.mockImplementation(async (path: string) => {
		if (path === settingsPath) return { mode: 'resident', can_manage: true, resident_instances: [leaving] };
		if (path === `${base}/resident-one/disconnect/status`) return { state: 'running', error_code: null, name: 'Lab station', step: 'clean', report: null };
		return read(path);
	});
	render(Detail);
	expect(await screen.findByText(new RegExp(tl('step.clean')))).toBeTruthy();
	expect((screen.getByRole('button', { name: tl('action.disconnect') }) as HTMLButtonElement).disabled).toBe(true);
	expect((screen.getByRole('button', { name: tl('action.delete') }) as HTMLButtonElement).disabled).toBe(true);
	expect(mocks.get.mock.calls.some(([path]) => /\/(resize|protection|volumes)/.test(path))).toBe(false);
});

it('offers retry on a load failure without claiming the resident is missing', async () => {
	mocks.get.mockRejectedValueOnce(new Error('unavailable'));
	render(Detail);
	const alert = await screen.findByRole('alert');
	expect(alert.textContent).toContain(ti('gpuReservation.loadError'));
	expect(screen.queryByText(t('detail.notFound'))).toBeNull();
	await fireEvent.click(within(alert).getByRole('button', { name: tc('autoRefresh.refreshNow') }));
	expect(await screen.findByRole('heading', { name: 'Lab station' })).toBeTruthy();
});

it('shows managers the size change and the owner the notice on the booking', async () => {
	const load = mocks.get.getMockImplementation()!;
	mocks.get.mockImplementation(async (path: string) => {
		if (path.endsWith('/resize')) return { operation: null, can_start: false, confirmation_name: 'Lab station', affected: [] };
		if (path.endsWith('/volumes')) return { volumes: [], can_write: false };
		if (path === settingsPath) return { mode: 'resident', can_manage: true, resident_instances: [{ ...resident, management: 'managed', status: 'resizing', last_error_code: null }] };
		if (path.startsWith('/api/v1/gpu-reservations?')) return { items: [{ ...booking, last_error_code: 'gpu_resident_resizing' }], next_cursor: null };
		return load(path);
	});
	render(Detail);
	expect(await screen.findByRole('heading', { name: t('resize.title') })).toBeTruthy();
	expect(screen.getByText(t('resize.status'))).toBeTruthy();
	expect(within(screen.getByRole('region', { name: t('detail.bookings') })).getByText(t('resize.bookingWorking'))).toBeTruthy();
});

it('installs monitoring of an external server for managers only', async () => {
	const { t: te } = await import('$lib/i18n/ns/gpu-external');
	const external: ResidentInstance = {
		...resident, management: 'external', instance_id: null, status: 'ready', ready: true, last_error_code: null,
		capabilities: { packages: true, reboot: false },
		external: { address: '192.0.2.10', ssh_port: 22, os: 'Ubuntu 24.04.1 LTS', host_key_fingerprint: null },
	};
	let manager = true;
	const read = mocks.get.getMockImplementation()!;
	mocks.get.mockImplementation(async (path: string) => path === settingsPath
		? { mode: 'resident', can_manage: manager, resident_instances: [external] } : read(path));
	const page = render(Detail);
	mocks.post.mockResolvedValue({ state: 'queued', reason: null });
	await fireEvent.click(await screen.findByRole('button', { name: te('monitoring.install') }));
	expect(mocks.post.mock.calls[0][0]).toBe('/api/v1/gpu-reservations/external-servers/resident-one/monitoring');
	await screen.findByText(te('monitoring.queued'));
	page.unmount();
	manager = false;
	render(Detail);
	await screen.findByRole('heading', { name: 'Lab station' });
	expect(screen.queryByText(te('monitoring.title'))).toBeNull();
});

it.each([false, true])('links to instance settings only for managers (%s)', async (canManage) => {
	mocks.get.mockImplementationOnce(async () => ({ mode: 'resident', can_manage: canManage, resident_instances: [resident] }));
	render(Detail);
	await screen.findByRole('heading', { name: resident.name });
	const link = screen.queryByRole('link', { name: t('settings.title') });
	if (canManage) expect(link?.getAttribute('href')).toBe('/dashboard/compute/gpu-reservations/resident/resident-one/settings');
	else expect(link).toBeNull();
});

it.each(['resident', 'on_demand'] as const)('confirms the change from %s in the detail panel', async (mode) => {
	const next = mode === 'resident' ? 'on_demand' : 'resident';
	const power = { mode, state: 'on', failed: false, kept_on: null };
	mocks.get.mockImplementationOnce(async () => ({
		mode: 'resident', can_manage: true, resident_instances: [{ ...resident, status: 'ready', capabilities: { power: true }, power }],
	}));
	mocks.put.mockResolvedValueOnce({ ...power, mode: next });
	render(Detail);
	render(ConfirmDialog);
	const current = (value: string) => t('power.current', { mode: t(value === 'resident' ? 'power.resident' : 'power.onDemand') });
	const action = await screen.findByRole('button', { name: `${t('power.change')}: Lab station` });
	expect(screen.getByText(current(mode))).toBeTruthy();
	await fireEvent.click(action);
	let dialog = within(await screen.findByRole('dialog'));
	await fireEvent.click(dialog.getByRole('button', { name: tc('actions.cancel') }));
	expect(mocks.put).not.toHaveBeenCalled();
	expect(screen.getByText(current(mode))).toBeTruthy();
	await fireEvent.click(action);
	dialog = within(await screen.findByRole('dialog'));
	await fireEvent.click(dialog.getByRole('button', { name: t('power.change') }));
	expect(await screen.findByText(current(next))).toBeTruthy();
	expect(mocks.put).toHaveBeenCalledWith('/api/v1/gpu-reservations/resident-instances/resident-one/power',
		{ mode: next, confirm_shutdown: next === 'on_demand' }, expect.any(String), 'alpha');
});

it('does not display power policy or management explanations to a non-manager', async () => {
	mocks.get.mockImplementationOnce(async () => ({
		mode: 'resident', can_manage: false, resident_instances: [{
			...resident, capabilities: { power: false }, power: { mode: 'on_demand', state: 'on', failed: false, kept_on: 'guest_busy' },
		}],
	}));
	render(Detail);
	await screen.findByRole('heading', { name: 'Lab station' });
	expect(screen.queryByRole('button', { name: /Lab station/ })).toBeNull();
	for (const key of ['gpuHeld', 'guestBusy', 'rebootRestricted'] as const) expect(screen.queryByText(t(`power.${key}`))).toBeNull();
	expect(screen.queryByText(t('power.current', { mode: t('power.onDemand') }))).toBeNull();
});

it('shows the optional tool failure and next check separately from instance access', async () => {
	render(Detail);
	expect(await screen.findByText(t('tools.title'))).toBeTruthy();
	expect(screen.getByText(t('tools.checksum'))).toBeTruthy();
	const time = new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }).format(1800000000000);
	expect(screen.getByText(t('tools.retry', { time }))).toBeTruthy();
});
