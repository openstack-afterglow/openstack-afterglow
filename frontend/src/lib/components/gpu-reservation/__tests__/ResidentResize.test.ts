import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-resident';
import { bookingResizeNotice, residentResizeErrorText, residentResizeUnfinished } from '$lib/utils/residentStatus';
import ResidentResize from '../ResidentResize.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm/resize';
const small = { id: 'small', name: 'gpu.small', vcpus: 8, ram_mb: 16384 };
const large = { id: 'large', name: 'gpu.large', vcpus: 16, ram_mb: 65536, selectable: true };
const huge = { ...large, id: 'huge', name: 'gpu.huge', vcpus: 64, selectable: false };
const booking = { id: 'booking-1', user: 'researcher', status: 'active', starts_at: '2026-12-06T09:00:00Z', ends_at: '2026-12-06T11:00:00Z' };
const operation = {
	id: 'op', step: 'preflight', status: 'working', error_code: null as string | null, restoring: false,
	target: large, previous: small, started_at: '2026-12-06T10:00:00Z',
};
const idle = { operation: null as typeof operation | null, can_start: true, confirmation_name: 'Lab station', affected: [booking] };
let view = idle;
const onchanged = vi.fn();
const show = () => render(ResidentResize, { residentId: 'vm', token: 'test', projectId: 'project', onchanged });
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
async function openDialog(): Promise<HTMLElement> {
	show();
	await waitFor(() => expect(button(t('resize.action')).disabled).toBe(false));
	await fireEvent.click(button(t('resize.action')));
	const dialog = await screen.findByRole('dialog', { name: t('resize.action') });
	await within(dialog).findByRole('combobox');
	return dialog;
}
async function fill(dialog: HTMLElement, name = 'Lab station'): Promise<void> {
	await fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'large' } });
	await fireEvent.input(within(dialog).getByRole('textbox'), { target: { value: name } });
}
const submit = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: t('resize.start') }) as HTMLButtonElement;

beforeEach(() => {
	vi.resetAllMocks();
	view = idle;
	api.get.mockImplementation(async (url: string) => url === path ? view : { current: small, flavors: [large, huge] });
	api.post.mockImplementation(async () => { view = { ...idle, operation, can_start: false }; return operation; });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

it('needs a size, the exact name and the acknowledged bookings before it starts', async () => {
	const dialog = await openDialog();
	expect(within(dialog).getByText('researcher')).toBeTruthy();
	expect((within(dialog).getAllByRole('option') as HTMLOptionElement[]).find(row => row.value === 'huge')?.disabled).toBe(true);
	await fill(dialog, 'lab station');
	await fireEvent.click(within(dialog).getByRole('checkbox'));
	expect(submit(dialog).disabled).toBe(true);
	await fill(dialog);
	expect(submit(dialog).disabled).toBe(false);
	await fireEvent.click(within(dialog).getByRole('checkbox'));
	expect(submit(dialog).disabled).toBe(true);
	await fireEvent.click(within(dialog).getByRole('checkbox'));
	await fireEvent.click(submit(dialog));
	expect(api.post).toHaveBeenCalledExactlyOnceWith(path,
		{ flavor_id: 'large', confirmation: 'Lab station', affected_ids: ['booking-1'] }, 'test', 'project', expect.any(Object));
	await screen.findByText(t('resize.stepCheck'));
	expect(onchanged).toHaveBeenCalled();
});

it('withdraws the acknowledgement when other bookings are affected after a refusal', async () => {
	const dialog = await openDialog();
	await fill(dialog);
	await fireEvent.click(within(dialog).getByRole('checkbox'));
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
	expect(residentResizeErrorText('gpu_resident_resize_something_new')).toBe(t('resize.errorOther'));
	expect(residentResizeErrorText(null)).toBe(t('resize.errorOther'));
	expect(bookingResizeNotice({ status: 'active', last_error_code: 'gpu_resident_resizing' })).toBe(t('resize.bookingWorking'));
	expect(bookingResizeNotice({ status: 'waiting_capacity', last_error_code: 'gpu_resident_resize_attention' })).toBe(t('resize.bookingAttention'));
	expect(bookingResizeNotice({ status: 'active', last_error_code: 'gpu_resident_not_ready' })).toBeUndefined();
	expect(bookingResizeNotice({ status: 'completed', last_error_code: 'gpu_resident_resizing' })).toBeUndefined();
	expect(residentResizeUnfinished({ status: 'error', last_error_code: 'gpu_resident_resize_attention' })).toBe(true);
	expect(residentResizeUnfinished({ status: 'error', last_error_code: 'gpu_resident_instance_missing' })).toBe(false);
});
