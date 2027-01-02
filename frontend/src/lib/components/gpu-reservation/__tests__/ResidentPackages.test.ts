import { t as tr } from '$lib/i18n/ns/gpu-resident';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/gpu-packages';
import { packageErrorText, parsePackages, type PackageDetail, type PackageInstance, type PackageOperation } from '$lib/utils/gpuPackages';
import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
import { bookingResizeNotice } from '$lib/utils/residentStatus';
import ResidentPackages from '../ResidentPackages.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));

const path = '/api/v1/gpu-reservations/resident-packages';
const booking = { id: 'booking-1', user: 'researcher', status: 'active', starts_at: '2026-12-25T09:00:00Z', ends_at: '2026-12-25T11:00:00Z' };
const gpu = { state: 'ok' as const, kernel_version: '550.1', library_version: '550.1', devices: 2 };
const checked: PackageOperation = {
	id: 'check-a', resident_id: 'a', kind: 'check', status: 'succeeded', step: 'running', phase: null, error_code: null, cancel_requested: false,
	request: { update: 'all', packages: [], include_gpu: false, removals: [] }, actor: 'manager', created_at: '2026-12-25T08:00:00Z',
	started_at: '2026-12-25T08:00:00Z', finished_at: '2026-12-25T08:01:00Z',
	report: {
		os: { id: 'ubuntu', version: '22.04' }, kernel: '5.15.0-1-generic', totals: { pending: 12, security: 3, held: 1, changed: 0 },
		steps: { upgrade: { state: 'planned', code: null } }, warnings: [], gpu, gpu_before: null, reboot_required: false,
	},
};
const detail: PackageDetail = {
	...checked, log: '', changed: [], removals: [], blocked: [], unknown: [],
	pending: [
		{ name: 'openssl', old: '3.0.2-0', new: '3.0.2-1', security: true, hold: null },
		{ name: 'nvidia-driver-550', old: '550.1', new: '550.2', security: false, hold: 'protected' },
	],
	plan: [{ step: 'upgrade', action: 'upgrade', name: 'openssl', old: '3.0.2-0', new: '3.0.2-1' }],
};
const alpha: PackageInstance = {
	resident_id: 'a', name: 'Lab A', gpu_count: 2, status: 'ready', blocker: null, operation: checked, reported: checked,
	check_id: 'check-a', removals: [], affected: [booking],
};
const beta: PackageInstance = { ...alpha, resident_id: 'b', name: 'Lab B', operation: null, reported: null, check_id: null, affected: [] };
let instances: PackageInstance[];
let details: Record<string, PackageDetail>;

const show = () => render(ResidentPackages, { token: 'test', projectId: 'project' });
const button = (name: string, scope: HTMLElement = document.body) => within(scope).getByRole('button', { name }) as HTMLButtonElement;
const box = (name: string, scope: HTMLElement = document.body) => within(scope).getByRole('checkbox', { name }) as HTMLInputElement;
async function choose(...names: string[]): Promise<void> {
	await screen.findByText('Lab A');
	for (const name of names) await fireEvent.click(box(t('select', { name })));
}
async function openReview(): Promise<HTMLElement> {
	await fireEvent.click(button(t('review')));
	return screen.findByRole('dialog', { name: t('run.title') });
}

beforeEach(() => {
	vi.resetAllMocks();
	instances = [alpha, beta];
	details = { 'check-a': detail };
	api.get.mockImplementation(async (url: string) => url === path ? { instances, max_packages: 32 } : details[url.split('/').at(-1)!]);
	api.post.mockImplementation(async (_url: string, body: { resident_ids?: string[]; instances?: { resident_id: string }[] }) => ({
		items: (body.resident_ids ?? body.instances?.map(row => row.resident_id) ?? []).map(id => ({ resident_id: id, operation: checked, error_code: null })),
	}));
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('package names', () => {
	it('accepts names, architectures and versions, and refuses options, paths and archives before the server does', () => {
		expect(parsePackages('htop, vim=2:9.1.0016-1ubuntu7.3\n libc6:amd64  htop')).toEqual({ names: ['htop', 'vim=2:9.1.0016-1ubuntu7.3', 'libc6:amd64'], invalid: [] });
		const refused = ['-y', '--allow-downgrades', './x.deb', 'x.deb', 'https://example.org/x.deb', 'htop;reboot', '$(reboot)', 'htop-', 'lib*'];
		expect(parsePackages(refused.join(' ')).invalid).toEqual(refused);
	});

	it('explains names that cannot be used and offers no check with them', async () => {
		show();
		await choose('Lab A');
		await fireEvent.input(screen.getByRole('textbox', { name: t('packages') }), { target: { value: 'htop --purge' } });
		expect(screen.getByText(t('packages.invalid', { names: '--purge' }))).toBeTruthy();
		expect(button(t('check')).disabled).toBe(true);
	});
});

describe('checking', () => {
	it('shows system, updates, held packages, GPU and bookings of every instance', async () => {
		instances = [{ ...alpha, reported: { ...checked, report: { ...checked.report!, reboot_required: true } } }, beta];
		show();
		await screen.findByText(new RegExp('Ubuntu 22.04'));
		expect(document.body.textContent).toContain(t('row.pending', { pending: 12, security: 3 }));
		expect(document.body.textContent).toContain(t('row.held', { count: 1 }));
		expect(screen.getByText(t('gpu.ok', { count: 2, version: '550.1' }))).toBeTruthy();
		expect(screen.getByText(t('row.bookings', { count: 1 }))).toBeTruthy();
		expect(screen.getByText(t('row.reboot'))).toBeTruthy();
		expect(screen.getByText(t('row.unchecked'))).toBeTruthy();
	});

	it('checks every chosen instance with one request and shows each refusal next to its instance', async () => {
		show();
		await choose('Lab A', 'Lab B');
		await fireEvent.click(button(t('update.security')));
		await fireEvent.input(screen.getByRole('textbox', { name: t('packages') }), { target: { value: 'htop' } });
		api.post.mockResolvedValueOnce({ items: [
			{ resident_id: 'a', operation: checked, error_code: null },
			{ resident_id: 'b', operation: null, error_code: 'gpu_resident_packages_volume_busy' },
		] });
		await fireEvent.click(button(t('check')));
		expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/check`,
			{ resident_ids: ['a', 'b'], update: 'security', packages: ['htop'], include_gpu: false }, 'test', 'project', expect.any(Object));
		await screen.findByText(t('error.volumeBusy'));
	});
});

describe('running', () => {
	it('shows the plan and the held packages and needs the bookings to be confirmed', async () => {
		show();
		await choose('Lab A', 'Lab B');
		const dialog = await openReview();
		await within(dialog).findByText('openssl');
		expect(within(dialog).getByText('nvidia-driver-550')).toBeTruthy();
		expect(within(dialog).getByText('researcher')).toBeTruthy();
		expect(within(dialog).getByText(t('run.skipped', { names: 'Lab B' }))).toBeTruthy();
		const start = button(t('run.start'), dialog);
		expect(start.disabled).toBe(true);
		await fireEvent.click(box(t('bookings.agree'), dialog));
		expect(start.disabled).toBe(false);
		await fireEvent.click(start);
		expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/run`,
			{ instances: [{ resident_id: 'a', check_id: 'check-a', affected_ids: ['booking-1'], removals: [] }] }, 'test', 'project', expect.any(Object));
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
	});

	it('withdraws the confirmation when other bookings are affected', async () => {
		show();
		await choose('Lab A');
		const dialog = await openReview();
		await within(dialog).findByText('openssl');
		await fireEvent.click(box(t('bookings.agree'), dialog));
		instances = [{ ...alpha, affected: [booking, { ...booking, id: 'booking-2', user: 'second' }] }];
		api.post.mockResolvedValueOnce({ items: [{ resident_id: 'a', operation: null, error_code: 'gpu_resident_packages_confirmation' }] });
		await fireEvent.click(button(t('run.start'), dialog));
		await within(dialog).findByText('second');
		expect(within(dialog).getByText(t('error.confirmation'))).toBeTruthy();
		expect(button(t('run.start'), dialog).disabled).toBe(true);
	});

	it('removes nothing without the agreement to the exact list', async () => {
		const removal = { ...checked, report: { ...checked.report!, steps: { upgrade: { state: 'planned' as const, code: 'removal_required' } } } };
		instances = [{ ...alpha, affected: [], reported: removal, operation: removal, removals: ['old-lib', 'old-tool'] }];
		show();
		await choose('Lab A');
		const dialog = await openReview();
		await within(dialog).findByText('old-lib, old-tool');
		expect(button(t('run.start'), dialog).disabled).toBe(true);
		await fireEvent.click(box(t('removals.agree'), dialog));
		await fireEvent.click(button(t('run.start'), dialog));
		expect(api.post.mock.calls[0][1].instances[0].removals).toEqual(['old-lib', 'old-tool']);
	});

	it('leaves removals out when they are optional and not agreed', async () => {
		instances = [{ ...alpha, affected: [], removals: ['old-lib'] }];
		show();
		await choose('Lab A');
		const dialog = await openReview();
		await within(dialog).findByText(t('removals.optional'));
		await fireEvent.click(button(t('run.start'), dialog));
		expect(api.post.mock.calls[0][1].instances[0].removals).toEqual([]);
	});

	it('only runs what was checked: another choice needs another check', async () => {
		show();
		await choose('Lab A');
		expect(button(t('review')).disabled).toBe(false);
		await fireEvent.click(box(t('includeGpu')));
		expect(button(t('review')).disabled).toBe(true);
		expect(screen.getByText(t('review.none'))).toBeTruthy();
	});

	it('does not claim that nothing happened when the answer was lost', async () => {
		show();
		await choose('Lab A');
		api.post.mockRejectedValueOnce(new Error('network'));
		await fireEvent.click(button(t('check')));
		await screen.findByText(t('requestFailed'));
		api.post.mockRejectedValueOnce(new ApiError(422, 'invalid'));
		await fireEvent.click(button(t('check')));
		await screen.findByText(t('requestInvalid'));
	});
});

describe('progress and results', () => {
	const working: PackageOperation = { ...checked, id: 'run-a', kind: 'run', status: 'working', phase: 'download', finished_at: null, report: null };

	it('polls the real phase of each instance and can ask to stop', async () => {
		vi.useFakeTimers();
		instances = [{ ...alpha, blocker: 'gpu_resident_packages_in_progress', operation: working }, beta];
		show();
		await vi.advanceTimersByTimeAsync(0);
		expect(screen.getByText(`${t('kind.run')}: ${t('phase.download')}`)).toBeTruthy();
		await fireEvent.click(button(`${t('cancel')} Lab A`));
		expect(api.post).toHaveBeenCalledWith(`${path}/run-a/cancel`, {}, 'test', 'project', expect.any(Object));
		instances = [{ ...alpha, operation: { ...working, phase: 'upgrade', cancel_requested: true } }, beta];
		await vi.advanceTimersByTimeAsync(4000);
		expect(screen.getByText(`${t('kind.run')}: ${t('phase.upgrade')}`)).toBeTruthy();
		expect(screen.getByText(t('cancel.requested'))).toBeTruthy();
		expect(screen.queryByRole('button', { name: `${t('cancel')} Lab A` })).toBeNull();
	});

	it('reports a driver and library mismatch and shows guest text only as text', async () => {
		const broken: PackageOperation = {
			...working, status: 'partial', error_code: 'gpu_resident_packages_gpu_broken', finished_at: '2026-12-25T08:30:00Z',
			report: { ...checked.report!, warnings: ['gpu_broken'], reboot_required: true, gpu_before: gpu,
				gpu: { state: 'mismatch', kernel_version: '550.1', library_version: '550.2', devices: 0 }, totals: { pending: 0, security: 0, held: 0, changed: 1 } },
		};
		details['run-a'] = {
			...detail, ...broken, pending: [], plan: [], changed: [{ action: 'upgraded', name: 'nvidia-driver-550', old: '550.1', new: '550.2' }],
			log: 'Setting up <img src=x onerror=alert(1)>\n',
		};
		instances = [{ ...alpha, operation: broken, reported: broken, check_id: null }];
		show();
		expect((await screen.findAllByText(t('gpu.mismatch', { kernel: '550.1', library: '550.2' }))).length).toBe(1);
		expect(screen.getByText(t('error.gpu'))).toBeTruthy();
		await fireEvent.click(button(`${t('details')} Lab A`));
		const dialog = await screen.findByRole('dialog', { name: t('detail.title', { name: 'Lab A' }) });
		await within(dialog).findByText('550.1 → 550.2');
		expect(within(dialog).getByText(t('gpu.ok', { count: 2, version: '550.1' }))).toBeTruthy();
		expect(within(dialog).getByText(/<img src=x onerror=alert\(1\)>/)).toBeTruthy();
		expect(document.querySelector('img')).toBeNull();
	});

	it('restarts only as a separate confirmed action', async () => {
		instances = [{ ...alpha, reported: { ...checked, report: { ...checked.report!, reboot_required: true } } }];
		show();
		await fireEvent.click(await screen.findByRole('button', { name: t('reboot.title', { name: 'Lab A' }) }));
		const dialog = await screen.findByRole('dialog', { name: t('reboot.title', { name: 'Lab A' }) });
		expect(button(t('reboot.action'), dialog).disabled).toBe(true);
		await fireEvent.click(box(t('bookings.agree'), dialog));
		await fireEvent.click(button(t('reboot.action'), dialog));
		expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/reboot`, { instances: [{ resident_id: 'a', affected_ids: ['booking-1'] }] }, 'test', 'project', expect.any(Object));
	});

	it('says that a needed restart is blocked by the setting of the server, and offers none', async () => {
		const updated: PackageOperation = { ...checked, kind: 'run', report: { ...checked.report!, reboot_required: true } };
		instances = [{ ...alpha, operation: updated, reported: updated, check_id: null, reboot_allowed: false }];
		details['check-a'] = { ...detail, ...updated };
		show();
		await screen.findByText(t('reboot.blocked'));
		const href = `/dashboard/compute/gpu-reservations/resident/${alpha.resident_id}/settings`;
		expect(screen.getByRole('link', { name: tr('settings.title') }).getAttribute('href')).toBe(href);
		expect(screen.getByText(t('row.reboot'))).toBeTruthy();
		expect(screen.queryByRole('button', { name: t('reboot.title', { name: 'Lab A' }) })).toBeNull();
		await fireEvent.click(button(`${t('details')} Lab A`));
		const dialog = await screen.findByRole('dialog', { name: t('detail.title', { name: 'Lab A' }) });
		await within(dialog).findByText(t('reboot.blocked'));
		expect(within(dialog).getByRole('link', { name: tr('settings.title') }).getAttribute('href')).toBe(href);
	});

	it('leaves servers that must not restart out of kernel and driver changes, with the reason', async () => {
		instances = [{ ...alpha, reboot_allowed: false }, { ...beta, reboot_allowed: true }];
		show();
		await choose('Lab A', 'Lab B');
		expect(button(t('review')).disabled).toBe(false);
		await fireEvent.click(box(t('includeGpu')));
		expect(screen.getByText(t('includeGpu.blocked', { names: 'Lab A' }))).toBeTruthy();
		await fireEvent.click(button(t('check')));
		expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/check`,
			{ resident_ids: ['b'], update: 'all', packages: [], include_gpu: true }, 'test', 'project', expect.any(Object));
	});

	it('offers another try when the status cannot be loaded', async () => {
		api.get.mockRejectedValueOnce(new Error('network'));
		show();
		await screen.findByText(t('loadFailed'));
		await fireEvent.click(button(tc('autoRefresh.refreshNow')));
		await screen.findByText('Lab A');
		expect(screen.queryByText(t('loadFailed'))).toBeNull();
	});
});

it('tells the people who booked and never shows an internal code', () => {
	expect(bookingResizeNotice({ status: 'active', last_error_code: 'gpu_resident_packages_running' })).toBe(t('booking.running'));
	expect(bookingResizeNotice({ status: 'scheduled', last_error_code: 'gpu_resident_packages_rebooting' })).toBe(t('booking.rebooting'));
	expect(bookingResizeNotice({ status: 'completed', last_error_code: 'gpu_resident_packages_running' })).toBeUndefined();
	expect(packageErrorText('gpu_resident_packages_something_new')).toBe(t('error.other'));
	expect(reservationErrorCodeText('gpu_resident_packages_in_progress')).toBe(t('error.inProgress'));
});
