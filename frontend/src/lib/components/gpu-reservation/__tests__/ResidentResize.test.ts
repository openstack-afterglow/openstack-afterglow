import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import type { ResidentSizeOptions } from '$lib/utils/residentSize';
import { bookingResizeNotice, residentResizeErrorText, residentResizeUnfinished } from '$lib/utils/residentStatus';
import ResidentResize from '../ResidentResize.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm/resize';
const GIB = 1024;
const small = { vcpus: 14, ram_mb: 64 * GIB };
const large = { vcpus: 16, ram_mb: 80 * GIB };
const booking = { id: 'booking-1', user: 'researcher', status: 'active', starts_at: '2026-12-06T09:00:00Z', ends_at: '2026-12-06T11:00:00Z' };
const operation = {
	id: 'op', step: 'preflight', status: 'working', error_code: null as string | null, restoring: false,
	target: large, previous: small, started_at: '2026-12-06T10:00:00Z',
};
const idle = { operation: null as typeof operation | null, can_start: true, confirmation_name: 'Lab station', affected: [booking] };
const region = (vcpus: number, gib: number) => ({ vcpus: { min: 2, max: vcpus, step: 2 }, ram_mb: { min: GIB, max: gib * GIB, step: GIB } });
/** The instance's own host has room for 20 vCPU and 80 GiB, another one for 48 vCPU and 32 GiB. */
function sizes(changes: Partial<ResidentSizeOptions> = {}, regions = [region(20, 80), region(48, 32)]): ResidentSizeOptions {
	return {
		checked_at: '2026-12-06T10:00:00Z', status: regions.length ? 'available' : 'insufficient',
		gpu_profiles: [{ id: 'h100', name: 'NVIDIA H100' }],
		variants: [{ gpu_profile_id: 'h100', gpu_count: 2, status: regions.length ? 'available' : 'insufficient', regions, preview: null }],
		current: { ...small, gpu_profile_id: 'h100', gpu_count: 2 },
		quota: { vcpus: null, ram_mb: null },
		...changes,
	};
}
let view = idle;
let options = sizes();
const onchanged = vi.fn();
const show = () => render(ResidentResize, { residentId: 'vm', token: 'test', projectId: 'project', onchanged });
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const cpu = () => screen.getByRole('spinbutton', { name: tw('composer.cores') }) as HTMLInputElement;
const memory = () => screen.getByRole('spinbutton', { name: tw('composer.ram') }) as HTMLInputElement;
const type = (input: HTMLElement, value: string | number) => fireEvent.input(input, { target: { value: String(value) } });
const row = (name: string) => within(screen.getByRole('rowheader', { name }).closest('tr')!).getAllByRole('cell').map(cell => cell.textContent);
async function openDialog(): Promise<HTMLElement> {
	show();
	await waitFor(() => expect(button(t('resize.action')).disabled).toBe(false));
	await fireEvent.click(button(t('resize.action')));
	return screen.findByRole('dialog', { name: t('resize.action') });
}
async function openControls(): Promise<HTMLElement> {
	const dialog = await openDialog();
	await waitFor(cpu);
	return dialog;
}
async function confirm(dialog: HTMLElement, name = 'Lab station'): Promise<void> {
	await type(within(dialog).getByRole('textbox'), name);
	const checkbox = within(dialog).queryByRole('checkbox') as HTMLInputElement | null;
	if (checkbox && !checkbox.checked) await fireEvent.click(checkbox);
}
const submit = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: t('resize.start') }) as HTMLButtonElement;

beforeEach(() => {
	vi.resetAllMocks();
	view = idle;
	options = sizes();
	api.get.mockImplementation(async (url: string) => {
		if (url === path) return view;
		expect(url).toBe(`${path}/composer-options`);
		return options;
	});
	api.post.mockImplementation(async () => { view = { ...idle, operation, can_start: false }; return operation; });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

it('starts at the current size and needs a change, the exact name and the acknowledged bookings', async () => {
	const dialog = await openControls();
	expect([cpu().value, memory().value]).toEqual(['14', '64']);
	expect(row('vCPU')).toEqual(['14', '14']);
	expect(row(t('resize.memory'))).toEqual(['64 GiB', '64 GiB']);
	expect(row(t('resize.gpuFixed'))).toEqual([t('row.gpu', { profile: 'NVIDIA H100', count: 2 })]);
	// Neither a list of flavors nor a control for the GPU.
	expect(within(dialog).queryByRole('combobox')).toBeNull();
	expect(within(dialog).getAllByRole('spinbutton')).toHaveLength(2);
	expect(within(dialog).getByText('Lab station').tagName).toBe('CODE');
	await confirm(dialog);
	expect(submit(dialog).disabled).toBe(true);

	await type(cpu(), 16);
	await type(memory(), 80);
	expect(row('vCPU')).toEqual(['14', '16']);
	expect(row(t('resize.memory'))).toEqual(['64 GiB', '80 GiB']);
	expect(submit(dialog).disabled).toBe(false);
	await confirm(dialog, 'lab station');
	expect(submit(dialog).disabled).toBe(true);
	await confirm(dialog);
	await fireEvent.click(within(dialog).getByRole('checkbox'));
	expect(submit(dialog).disabled).toBe(true);
	await fireEvent.click(within(dialog).getByRole('checkbox'));
	await fireEvent.click(submit(dialog));
	expect(api.post).toHaveBeenCalledExactlyOnceWith(path,
		{ vcpus: 16, ram_mb: 80 * GIB, confirmation: 'Lab station', affected_ids: ['booking-1'] }, 'test', 'project', expect.any(Object));
	await screen.findByText(t('resize.stepCheck'));
	expect(onchanged).toHaveBeenCalled();
});

it('changes one resource and sends the other one as it is', async () => {
	const dialog = await openControls();
	await confirm(dialog);
	await type(memory(), 72);
	await fireEvent.click(submit(dialog));
	expect(api.post.mock.calls[0][1]).toMatchObject({ vcpus: 14, ram_mb: 72 * GIB });
});

it('shows an odd current size without an error and never changes it by itself', async () => {
	options = sizes({ current: { vcpus: 15, ram_mb: 65000, gpu_profile_id: 'h100', gpu_count: 2 } });
	const dialog = await openControls();
	const gib = 65000 / 1024;
	expect([cpu().value, memory().value]).toEqual(['15', String(gib)]);
	expect(row('vCPU')).toEqual(['15', '15']);
	expect(within(dialog).queryByRole('alert', { name: /./ })).toBeNull();
	expect(cpu().getAttribute('aria-invalid')).not.toBe('true');
	await confirm(dialog);
	expect(submit(dialog).disabled).toBe(true);

	await type(cpu(), 16);
	// The memory stays, and it is said that it has to be chosen too.
	expect(memory().value).toBe(String(gib));
	expect(within(dialog).getByText(t('resize.reasonKeep', { value: '63.477 GiB' }))).toBeTruthy();
	expect(submit(dialog).disabled).toBe(true);
	await type(memory(), 64);
	expect(submit(dialog).disabled).toBe(false);
	// Back to what the instance has: that is no change.
	await type(cpu(), 15);
	await type(memory(), gib);
	expect(cpu().getAttribute('aria-invalid')).not.toBe('true');
	expect(submit(dialog).disabled).toBe(true);
});

it('explains quota, host and combination limits and values between the steps', async () => {
	options = sizes({ quota: { vcpus: 60, ram_mb: 100 * GIB } });
	const dialog = await openControls();
	expect(within(dialog).getByText(t('resize.quotaLimit', { vcpus: '60 vCPU', ram: '100 GiB' }))).toBeTruthy();
	await confirm(dialog);
	const refused = async (input: HTMLElement, value: number, text: string) => {
		await type(input, value);
		expect(within(dialog).getByText(text)).toBeTruthy();
		expect(submit(dialog).disabled).toBe(true);
	};
	await refused(cpu(), 64, t('resize.reasonQuota', { max: '60 vCPU' }));
	await refused(cpu(), 50, t('resize.reasonHost', { min: '2 vCPU', max: '48 vCPU' }));
	await refused(cpu(), 24, t('resize.reasonTogether', { max: '20 vCPU' }));
	await refused(cpu(), 15, t('resize.reasonStep'));
	expect(row('vCPU')).toEqual(['14', '—']);
	await type(cpu(), 14);
	await refused(memory(), 101, t('resize.reasonQuota', { max: '100 GiB' }));
	await refused(memory(), 81, t('resize.reasonHost', { min: '1 GiB', max: '80 GiB' }));
	await type(memory(), 32);
	await type(cpu(), 48);
	expect(submit(dialog).disabled).toBe(false);
	expect(api.post).not.toHaveBeenCalled();
});

it('says when no other size is possible or when it could not be checked', async () => {
	options = sizes({}, []);
	let dialog = await openControls();
	expect(within(dialog).getByText(t('resize.noSizes'))).toBeTruthy();
	expect(cpu().value).toBe('14');
	cleanup();

	options = { ...sizes({ status: 'unavailable', gpu_profiles: [], quota: null }), variants: [] };
	dialog = await openDialog();
	await within(dialog).findByText(t('resize.errorUnchecked'));
	expect(row('vCPU')[0]).toBe('14');
	expect(within(dialog).queryByRole('spinbutton')).toBeNull();
	expect(submit(dialog).disabled).toBe(true);
	options = sizes();
	await fireEvent.click(within(dialog).getByRole('button', { name: tc('autoRefresh.refreshNow') }));
	await waitFor(cpu);
});

it('waits while a new size is prepared and then starts, without asking again', async () => {
	const dialog = await openControls();
	await confirm(dialog);
	await type(cpu(), 18);
	vi.useFakeTimers();
	const accepted = api.post.getMockImplementation()!;
	api.post.mockRejectedValueOnce(new ApiError(409, 'gpu_resident_resize_preparing'));
	await fireEvent.click(submit(dialog));
	await vi.advanceTimersByTimeAsync(1000);
	expect(within(dialog).getByText(t('resize.preparing'))).toBeTruthy();
	expect(submit(dialog).disabled).toBe(true);
	api.post.mockImplementation(accepted);
	await vi.advanceTimersByTimeAsync(2000);
	expect(api.post).toHaveBeenCalledTimes(2);
	expect(api.post.mock.calls[1][1]).toEqual(api.post.mock.calls[0][1]);
	expect(screen.queryByRole('dialog')).toBeNull();
});

it('stops waiting after a while and keeps the choice for another try', async () => {
	const dialog = await openControls();
	await confirm(dialog);
	await type(cpu(), 18);
	vi.useFakeTimers();
	api.post.mockRejectedValue(new ApiError(409, 'gpu_resident_resize_preparing'));
	await fireEvent.click(submit(dialog));
	await vi.advanceTimersByTimeAsync(60_000);
	expect(api.post).toHaveBeenCalledTimes(5);
	expect(within(dialog).getByText(t('resize.errorPreparing'))).toBeTruthy();
	expect(cpu().value).toBe('18');
	expect(submit(dialog).disabled).toBe(false);
});

it('checks the limits again after a refusal', async () => {
	const dialog = await openControls();
	await confirm(dialog);
	await type(cpu(), 20);
	options = sizes({}, [region(16, 80)]);
	api.post.mockRejectedValue(new ApiError(409, 'gpu_resident_resize_capacity'));
	await fireEvent.click(submit(dialog));
	await within(dialog).findByText(t('resize.errorCapacity'));
	await within(dialog).findByText(t('resize.reasonHost', { min: '2 vCPU', max: '16 vCPU' }));
	expect(cpu().value).toBe('20');
	expect(submit(dialog).disabled).toBe(true);
});

it('withdraws the acknowledgement when other bookings are affected after a refusal', async () => {
	const dialog = await openControls();
	await type(cpu(), 16);
	await confirm(dialog);
	api.post.mockImplementationOnce(async () => {
		view = { ...idle, affected: [booking, { ...booking, id: 'booking-2', user: 'second' }] };
		throw new ApiError(409, 'gpu_resident_resize_confirmation');
	});
	await fireEvent.click(submit(dialog));
	await within(dialog).findByText(t('resize.errorChanged'));
	await within(dialog).findByText('second');
	expect(submit(dialog).disabled).toBe(true);
});

it('explains a failure that kept the instance and offers to continue only when attention is needed', async () => {
	view = { ...idle, operation: { ...operation, status: 'failed', error_code: 'gpu_resident_resize_capacity' } };
	show();
	await screen.findByText(t('resize.errorCapacity'));
	expect(screen.queryByRole('button', { name: t('resize.retry') })).toBeNull();
	cleanup();

	view = { ...idle, can_start: false, operation: { ...operation, status: 'attention', error_code: 'gpu_resident_resize_port_missing' } };
	show();
	await screen.findByText(t('resize.attention'));
	expect(screen.getByText(t('resize.errorIdentity'))).toBeTruthy();
	expect(button(t('resize.action')).disabled).toBe(true);
	await fireEvent.click(button(t('resize.retry')));
	expect(api.post).toHaveBeenCalledWith(`${path}/retry`, {}, 'test', 'project', expect.any(Object));
});

it('polls while it works and reports the end to the page', async () => {
	vi.useFakeTimers();
	view = { ...idle, can_start: false, operation: { ...operation, step: 'create', restoring: true } };
	show();
	await vi.advanceTimersByTimeAsync(0);
	expect(screen.getByText(t('resize.restoring'))).toBeTruthy();
	view = { ...idle, operation: { ...operation, status: 'restored', error_code: 'gpu_resident_resize_create_failed' } };
	await vi.advanceTimersByTimeAsync(4000);
	expect(screen.getByText(t('resize.errorNewServer'))).toBeTruthy();
	expect(onchanged).toHaveBeenCalledOnce();
});

it('never shows an internal code and never advises removing an unfinished instance', () => {
	expect(residentResizeErrorText('gpu_resident_resize_backup_running')).toBe(t('resize.errorCopying'));
	expect(residentResizeErrorText('gpu_resident_resize_something_new')).toBe(t('resize.errorOther'));
	expect(residentResizeErrorText(null)).toBe(t('resize.errorOther'));
	expect(bookingResizeNotice({ status: 'active', last_error_code: 'gpu_resident_resizing' })).toBe(t('resize.bookingWorking'));
	expect(bookingResizeNotice({ status: 'waiting_capacity', last_error_code: 'gpu_resident_resize_attention' })).toBe(t('resize.bookingAttention'));
	expect(bookingResizeNotice({ status: 'active', last_error_code: 'gpu_resident_not_ready' })).toBeUndefined();
	expect(bookingResizeNotice({ status: 'completed', last_error_code: 'gpu_resident_resizing' })).toBeUndefined();
	expect(residentResizeUnfinished({ status: 'error', last_error_code: 'gpu_resident_resize_attention' })).toBe(true);
	expect(residentResizeUnfinished({ status: 'error', last_error_code: 'gpu_resident_instance_missing' })).toBe(false);
});
