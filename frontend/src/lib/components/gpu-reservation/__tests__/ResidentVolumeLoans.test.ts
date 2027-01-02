import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tv } from '$lib/i18n/ns/volume';
import ResidentVolumeLoans from '../ResidentVolumeLoans.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm/volumes/loans';
const loan = {
	id: 'loan-id', volume_id: 'free', name: 'dataset', size_gb: 100, source_project_id: 'mine',
	mount_path: '/mnt/afterglow/user/loan-loan-id/data', step: 'mounted', release_requested: false,
	last_error_code: null as string | null, is_owner: true,
};
const working = { ...loan, mount_path: null };
const disks = [
	{ id: 'free', name: 'dataset', size: 100, status: 'available', attachments: [] },
	{ id: 'used', name: 'other', size: 5, status: 'in-use', attachments: [{ server_id: 'elsewhere' }] },
];
let listing: object;
const answer = (loans: object[], extra: object = {}) => { listing = { loans, can_borrow: true, same_project: false, ...extra }; };
const view = (props: object = {}) => render(ResidentVolumeLoans, {
	residentId: 'vm', token: 'test', projectId: 'mine', instanceProjectId: 'lab',
	projects: [{ id: 'mine', name: 'My research' }, { id: 'lab', name: 'GPU lab' }], ...props,
});
const button = (key: 'borrow' | 'release' | 'retryNow', scope: HTMLElement = document.body) =>
	within(scope).queryByRole('button', { name: t(`loans.${key}`) }) as HTMLButtonElement | null;

async function openDialog(volume: string) {
	await waitFor(() => expect(button('borrow')?.disabled).toBe(false));
	await fireEvent.click(button('borrow')!);
	const dialog = await screen.findByRole('dialog', { name: t('loans.borrow') });
	await fireEvent.change(await within(dialog).findByRole('combobox'), { target: { value: volume } });
	const consent = within(dialog).queryByRole('checkbox', { name: t('loans.consent') });
	if (consent) await fireEvent.click(consent);
	return dialog;
}

beforeEach(() => {
	vi.resetAllMocks();
	answer([]);
	api.get.mockImplementation(async (url: string) => url === '/api/v1/volumes' ? disks : listing);
	api.post.mockResolvedValue({ ...working, step: 'out_create' });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

it('states the quota and visibility effect, then borrows from the current project', async () => {
	view();
	expect(screen.getByText(t('loans.quotaNotice', { project: 'GPU lab' }))).toBeTruthy();
	const dialog = await openDialog('free');
	expect(within(dialog).getByText(t('loans.quotaNotice', { project: 'GPU lab' }))).toBeTruthy();
	answer([{ ...working, step: 'out_accept_pending' }]);
	await fireEvent.click(button('borrow', dialog)!);
	expect(api.post).toHaveBeenCalledWith(path, { volume_id: 'free', accept_transfer: true }, 'test', 'mine',
		expect.objectContaining({ replayOnUnauthorized: false }));
	await screen.findByText(t('loans.stepTransfer'));
	expect(screen.getByText(t('loans.source', { project: 'My research' }))).toBeTruthy();
	expect(screen.queryByRole('dialog')).toBeNull();
});

it('explains the effect without a project name when the server does not name the project', async () => {
	view({ instanceProjectId: undefined });
	expect(screen.getByText(t('loans.quotaNoticeGeneric'))).toBeTruthy();
});

it('refuses a volume attached elsewhere with an explanation', async () => {
	view();
	const dialog = await openDialog('used');
	expect(within(dialog).getByText(t('loans.attached'))).toBeTruthy();
	expect(button('borrow', dialog)!.disabled).toBe(true);
	expect(api.post).not.toHaveBeenCalled();
});

it.each([
	['gpu_volume_loan_attached', 'attached'], ['gpu_volume_loan_permission', 'permission'],
	['gpu_volume_loan_return_unavailable', 'returnUnavailable'], ['gpu_volume_loan_source_quota', 'sourceQuota'],
	['gpu_volume_loan_snapshots', 'unsupported'], ['gpu_volume_loan_managed', 'managed'],
	['gpu_resident_volume_quota', null], ['something unexpected', 'failed'],
] as const)('keeps the dialog open and explains %s', async (code, key) => {
	api.post.mockRejectedValueOnce(new ApiError(409, code));
	view();
	const dialog = await openDialog('free');
	await fireEvent.click(button('borrow', dialog)!);
	await within(dialog).findByText(key ? t(`loans.${key}`) : t('volumes.quota'));
	expect(button('borrow', dialog)!.disabled).toBe(false);
});

it('shows the path once mounted, offers only a return and never a deletion', async () => {
	answer([loan]);
	const writeText = vi.fn().mockResolvedValue(undefined);
	Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
	view();
	await screen.findByText(loan.mount_path);
	expect(screen.getByText(t('loans.inUse'))).toBeTruthy();
	expect(screen.queryByRole('button', { name: t('volumes.remove') })).toBeNull();
	await fireEvent.click(screen.getByRole('button', { name: t('volumes.copy') }));
	await screen.findByRole('button', { name: t('volumes.copied') });
	expect(writeText).toHaveBeenCalledWith(loan.mount_path);
	api.post.mockResolvedValue({ ...working, release_requested: true });
	answer([{ ...working, release_requested: true }]);
	await fireEvent.click(button('release')!);
	expect(api.post).toHaveBeenCalledWith(`${path}/loan-id/release`, {}, 'test', 'mine', expect.any(Object));
	await screen.findByText(t('loans.returning'));
	expect(button('release')).toBeNull();
	expect(api.delete).not.toHaveBeenCalled();
});

it.each([
	['busy', 'unmount', 'busy'], ['return_quota', 'back_accept_pending', 'returnQuota'],
	['return_blocked', 'detach', 'returnBlocked'], ['volume_missing', 'back_create', 'volumeMissing'],
] as const)('keeps a delayed return (%s) visible with a manual retry', async (code, step, key) => {
	answer([{ ...working, step, release_requested: true, last_error_code: `gpu_volume_loan_${code}` }], { can_borrow: false });
	view();
	await screen.findByText(t(`loans.${key}`));
	expect(screen.getByText(t('loans.returning'))).toBeTruthy();
	await fireEvent.click(button('retryNow')!);
	expect(api.post).toHaveBeenCalledWith(`${path}/loan-id/release`, {}, 'test', 'mine', expect.any(Object));
});

it('keeps the reason of a finished loan and offers no action', async () => {
	answer([
		{ ...working, step: 'returned', last_error_code: 'gpu_volume_loan_filesystem' },
		{ ...working, id: 'two', step: 'refused', last_error_code: 'gpu_volume_loan_transfer_refused' },
	]);
	view();
	await screen.findByText(t('loans.filesystem'));
	expect(screen.getByText(t('loans.returned'))).toBeTruthy();
	expect(screen.getByText(t('loans.refused'))).toBeTruthy();
	expect(screen.getByText(t('loans.transferRefused'))).toBeTruthy();
	expect(button('release')).toBeNull();
	expect(button('retryNow')).toBeNull();
});

it('asks for a reservation before anything can be attached', async () => {
	answer([], { can_borrow: false, same_project: true });
	view();
	await screen.findByText(t('loans.booking'));
	expect(button('borrow')!.disabled).toBe(true);
});

it('attaches a volume of the instance’s own project directly, with one picker and no quota warning', async () => {
	answer([{ ...loan, direct: true, home_path: '~/data/dataset' }], { same_project: true });
	view({ projectId: 'lab' });
	await screen.findByText('~/data/dataset');
	expect(screen.queryByText(loan.mount_path)).toBeNull();
	expect(screen.getByText(t('loans.directNotice'))).toBeTruthy();
	expect(screen.queryByText(t('loans.quotaNotice', { project: 'GPU lab' }))).toBeNull();
	expect(screen.getByRole('button', { name: t('loans.detach') })).toBeTruthy();
	expect(button('release')).toBeNull();
	const dialog = await openDialog('free');
	expect(within(dialog).getByText(t('loans.chooseHelpDirect'))).toBeTruthy();
	await fireEvent.click(button('borrow', dialog)!);
	expect(api.post).toHaveBeenCalledWith(path, { volume_id: 'free', accept_transfer: false }, 'test', 'lab', expect.any(Object));
});

it('shows the real path and the reason when the name is taken in the home directory', async () => {
	answer([{ ...loan, home_path: null, last_error_code: 'gpu_volume_loan_home_blocked' }]);
	view();
	await screen.findByText(loan.mount_path);
	expect(screen.getByText(t('volumes.homeBlocked'))).toBeTruthy();
});

it('polls quickly while moving and slowly while mounted, and stops after leaving', async () => {
	vi.useFakeTimers();
	const listed = () => api.get.mock.calls.length;
	answer([{ ...working, step: 'attach_pending' }]);
	const instance = view();
	await vi.advanceTimersByTimeAsync(0);
	await tick();
	expect(screen.getByText(t('volumes.stepAttach'))).toBeTruthy();
	answer([loan]);
	await vi.advanceTimersByTimeAsync(4000);
	await tick();
	expect(screen.getByText(loan.mount_path)).toBeTruthy();
	const calls = listed();
	await vi.advanceTimersByTimeAsync(4000);
	expect(listed()).toBe(calls);
	// The booking ended meanwhile; the page notices without any action.
	answer([{ ...working, step: 'unmount_pending' }], { can_borrow: false });
	await vi.advanceTimersByTimeAsync(26000);
	await tick();
	expect(screen.getByText(t('loans.returning'))).toBeTruthy();
	instance.unmount();
	const last = listed();
	await vi.advanceTimersByTimeAsync(31000);
	expect(listed()).toBe(last);
});

it('keeps the last known loans when a refresh fails', async () => {
	vi.useFakeTimers();
	answer([loan]);
	view();
	await vi.advanceTimersByTimeAsync(0);
	await tick();
	api.get.mockRejectedValueOnce(new Error('offline'));
	await vi.advanceTimersByTimeAsync(30000);
	await tick();
	expect(screen.getByText(t('loans.loadFailed'))).toBeTruthy();
	expect(screen.getByText(loan.mount_path)).toBeTruthy();
});

it('needs an explicit agreement before a volume changes projects', async () => {
	view();
	const dialog = await openDialog('free');
	const consent = within(dialog).getByRole('checkbox', { name: t('loans.consent') });
	expect(button('borrow', dialog)!.disabled).toBe(false);
	await fireEvent.click(consent);
	expect(button('borrow', dialog)!.disabled).toBe(true);
});

it('creates a new volume in the project and never offers simultaneous attachment without a cluster file system', async () => {
	view();
	await waitFor(() => expect(button('borrow')?.disabled).toBe(false));
	await fireEvent.click(screen.getByRole('button', { name: t('loans.newVolume') }));
	const dialog = await screen.findByRole('dialog', { name: t('loans.newVolume') });
	const submit = within(dialog).getByRole('button', { name: t('loans.newVolume') }) as HTMLButtonElement;
	expect((within(dialog).getByRole('radio', { name: t('loans.several') }) as HTMLInputElement).disabled).toBe(true);
	expect(within(dialog).getByText(new RegExp(t('loans.severalUnavailable').slice(0, 30)))).toBeTruthy();
	const [name, size] = within(dialog).getAllByRole('textbox') as HTMLInputElement[];
	await fireEvent.input(name, { target: { value: 'results' } });
	await fireEvent.input(size, { target: { value: '0' } });
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: t('loans.consent') }));
	expect(submit.disabled).toBe(true);
	await fireEvent.input(size, { target: { value: '20' } });
	answer([{ ...working, step: 'new', initialize: true }]);
	await fireEvent.click(submit);
	expect(api.post).toHaveBeenCalledWith(`${path}/new`, { name: 'results', size_gb: 20, multiattach: false, accept_transfer: true }, 'test', 'mine', expect.any(Object));
	await screen.findByText(t('volumes.stepCreate'));
});

it('refuses a multiattach volume that is already there', async () => {
	api.get.mockImplementation(async (url: string) => url === '/api/v1/volumes' ? [{ ...disks[0], multiattach: true }] : listing);
	view();
	const dialog = await openDialog('free');
	expect(within(dialog).getByText(t('loans.severalUnavailable'))).toBeTruthy();
	expect(button('borrow', dialog)!.disabled).toBe(true);
});

it('lists the volumes of the project with their type and attachment inside a booking', async () => {
	api.get.mockImplementation(async (url: string) => url === '/api/v1/volumes'
		? [{ ...disks[0], multiattach: false, volume_type: 'ceph' }, { ...disks[1], multiattach: true }, { ...disks[0], id: 'old', name: 'old' }] : listing);
	const submitted = vi.fn((event: Event) => event.preventDefault());
	const outer = document.createElement('form');
	outer.addEventListener('submit', submitted);
	document.body.append(outer);
	render(ResidentVolumeLoans, { target: outer, props: { residentId: 'vm', token: 'test', projectId: 'mine', embedded: true } });
	expect(await screen.findByText(t('loans.type', { type: 'ceph' }))).toBeTruthy();
	for (const key of ['single', 'several', 'modeUnknown'] as const) expect(screen.getByText(t(`loans.${key}`))).toBeTruthy();
	await fireEvent.click(screen.getByRole('button', { name: t('loans.newVolume') }));
	// The form opens in place: a second dialog inside the booking dialog would be cut off.
	expect(screen.queryByRole('dialog')).toBeNull();
	const group = screen.getByRole('group', { name: t('loans.newVolume') });
	const field = within(group).getAllByRole('textbox')[0];
	expect(await fireEvent.keyDown(field, { key: 'Enter' })).toBe(false);
	expect(submitted).not.toHaveBeenCalled();
	expect(api.post).not.toHaveBeenCalled();
	outer.remove();
});

it('says that a volume can be added once the booking has started', async () => {
	answer([], { can_borrow: false });
	view({ embedded: true, waiting: true });
	await screen.findByText(t('loans.waiting'));
	expect((screen.getByRole('button', { name: t('loans.newVolume') }) as HTMLButtonElement).disabled).toBe(true);
});

it('copies a volume that is in use elsewhere and attaches the copy, never the original', async () => {
	const copy = { id: 'copy', name: 'other-copy', size: 5, status: 'creating', attachments: [] };
	api.get.mockImplementation(async (url: string) => url === '/api/v1/volumes' ? disks
		: url === '/api/v1/volumes/copy' ? { ...copy, status: 'available' } : listing);
	api.post.mockImplementation(async (url: string) => {
		if (url.endsWith('/clone')) return copy;
		return { ...working, step: 'out_create' };
	});
	vi.useFakeTimers({ shouldAdvanceTime: true });
	view();
	const dialog = await openDialog('used');
	expect(button('borrow', dialog)!.disabled).toBe(true);
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: t('loans.useClone') }));
	expect(button('borrow', dialog)!.disabled).toBe(true); // The copy of a volume in use needs its own agreement.
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: tv('cloneModal.acceptInUse') }));
	await fireEvent.click(button('borrow', dialog)!);
	expect(api.post).toHaveBeenCalledWith('/api/v1/volumes/used/clone', { name: 'other-copy', size_gb: 5, allow_in_use: true },
		'test', 'mine', expect.objectContaining({ replayOnUnauthorized: false }));
	await within(dialog).findByText(t('loans.cloning', { name: 'other-copy' }));
	await vi.advanceTimersByTimeAsync(4000);
	await waitFor(() => expect(api.post).toHaveBeenLastCalledWith(path, { volume_id: 'copy', accept_transfer: true },
		'test', 'mine', expect.any(Object)));
	expect(api.post).toHaveBeenCalledTimes(2);
});

it('attaches the finished copy on a second try and does not make another one', async () => {
	const copy = { id: 'copy', name: 'dataset-copy', size: 100, status: 'available', attachments: [] };
	api.post.mockResolvedValueOnce(copy).mockRejectedValueOnce(new ApiError(409, 'gpu_volume_loan_permission'));
	view();
	const dialog = await openDialog('free');
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: t('loans.useClone') }));
	await fireEvent.click(button('borrow', dialog)!);
	await within(dialog).findByText(t('loans.permission'));
	await fireEvent.click(button('borrow', dialog)!);
	await waitFor(() => expect(api.post).toHaveBeenCalledTimes(3));
	expect(api.post.mock.calls.map(([url]) => url)).toEqual(['/api/v1/volumes/free/clone', path, path]);
	expect(api.post).toHaveBeenLastCalledWith(path, { volume_id: 'copy', accept_transfer: true }, 'test', 'mine', expect.any(Object));
});

it('explains why a copy cannot be made', async () => {
	api.post.mockRejectedValueOnce(new ApiError(409, 'volume_clone_quota'));
	view();
	const dialog = await openDialog('free');
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: t('loans.useClone') }));
	await fireEvent.click(button('borrow', dialog)!);
	await within(dialog).findByText(tv('cloneModal.quota'));
});
