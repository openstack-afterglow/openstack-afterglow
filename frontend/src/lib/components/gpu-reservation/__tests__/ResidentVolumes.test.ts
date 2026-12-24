import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-resident';
import ResidentVolumes from '../ResidentVolumes.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm/volumes';
const row = {
	id: 'data-id', name: 'data', size_gb: 10, target_size_gb: null, is_owner: true, access_user: 'user',
	mount_path: '/mnt/afterglow/user/data', operation: 'create', step: 'mounted', status: 'ready',
	last_error_code: null, revision: 4,
};
const view = () => render(ResidentVolumes, { residentId: 'vm', token: 'test', projectId: 'project' });
const click = (key: 'add' | 'extend' | 'remove' | 'retry' | 'copy') => fireEvent.click(screen.getByRole('button', { name: t(`volumes.${key}`) }));
const field = (dialog: HTMLElement, key: 'name' | 'size' | 'confirmation', value: string) =>
	fireEvent.input(within(dialog).getByRole('textbox', { name: t(`volumes.${key}`) }), { target: { value } });

beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockResolvedValue({ volumes: [row], can_write: true });
	api.post.mockResolvedValue(row);
	api.delete.mockResolvedValue(row);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it('shows mount, capacity and booking persistence, and copies the mount path', async () => {
	const writeText = vi.fn().mockResolvedValue(undefined);
	Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
	view();
	await screen.findByText(row.mount_path);
	expect(screen.getByText(t('row.disk', { value: '10' }))).toBeTruthy();
	expect(screen.getByText(t('volumes.persistent'))).toBeTruthy();
	await click('copy');
	await screen.findByRole('button', { name: t('volumes.copied') });
	expect(writeText).toHaveBeenCalledWith(row.mount_path);
});

it('adds a volume and preserves the draft on quota or limit rejection', async () => {
	api.post.mockRejectedValueOnce(new ApiError(409, 'gpu_resident_volume_quota'))
		.mockRejectedValueOnce(new ApiError(409, 'gpu_resident_volume_limit'));
	view();
	await screen.findByText(row.mount_path);
	await click('add');
	const dialog = await screen.findByRole('dialog', { name: t('volumes.add') });
	const submit = within(dialog).getByRole('button', { name: t('volumes.add') }) as HTMLButtonElement;
	expect(submit.disabled).toBe(true);
	await field(dialog, 'name', 'new-data');
	await field(dialog, 'size', '20');
	await fireEvent.click(submit);
	await within(dialog).findByText(t('volumes.quota'));
	await fireEvent.click(submit);
	await within(dialog).findByText(t('volumes.limit'));
	await fireEvent.click(submit);
	expect(api.post).toHaveBeenLastCalledWith(path, { name: 'new-data', size_gb: 20 }, 'test', 'project', expect.any(Object));
});

it('warns about unmounting and sends a revision for a strictly larger size', async () => {
	view();
	await screen.findByText(row.mount_path);
	await click('extend');
	const dialog = await screen.findByRole('dialog', { name: t('volumes.extend') });
	expect(within(dialog).getByText(t('volumes.extendWarning'))).toBeTruthy();
	const submit = within(dialog).getByRole('button', { name: t('volumes.extend') }) as HTMLButtonElement;
	await field(dialog, 'size', '10');
	expect(submit.disabled).toBe(true);
	await field(dialog, 'size', '12');
	await fireEvent.click(submit);
	expect(api.post).toHaveBeenCalledWith(`${path}/data-id/extend`, { revision: 4, size_gb: 12 }, 'test', 'project', expect.any(Object));
});

it('requires the exact volume name and allows deletion outside a booking', async () => {
	api.get.mockResolvedValue({ volumes: [row], can_write: false });
	view();
	await screen.findByText(t('volumes.booking'));
	expect(screen.queryByRole('button', { name: t('volumes.extend') })).toBeNull();
	await click('remove');
	const dialog = await screen.findByRole('dialog', { name: t('volumes.remove') });
	expect(within(dialog).getByText(t('volumes.removeWarning', { name: 'data' }))).toBeTruthy();
	const submit = within(dialog).getByRole('button', { name: t('volumes.remove') }) as HTMLButtonElement;
	await field(dialog, 'confirmation', 'Data');
	expect(submit.disabled).toBe(true);
	await field(dialog, 'confirmation', 'data');
	await fireEvent.click(submit);
	expect(api.delete).toHaveBeenCalledWith(`${path}/data-id`, 'test', 'project', expect.objectContaining({ jsonBody: { confirmation: 'data' } }));
});

it('polls the current working step, displays busy and supports retry', async () => {
	vi.useFakeTimers();
	const busy = { ...row, status: 'error', operation: 'extend', step: 'unmount', last_error_code: 'gpu_resident_volume_busy' };
	api.get.mockResolvedValueOnce({ volumes: [{ ...busy, status: 'working', last_error_code: null }], can_write: true })
		.mockResolvedValue({ volumes: [busy], can_write: true });
	const instance = view();
	await tick();
	await tick();
	expect(screen.getByText(t('volumes.stepUnmount'))).toBeTruthy();
	await vi.advanceTimersByTimeAsync(4000);
	await tick();
	expect(screen.getByText(t('volumes.busy'))).toBeTruthy();
	await click('retry');
	expect(api.post).toHaveBeenCalledWith(`${path}/data-id/retry`, {}, 'test', 'project', expect.any(Object));
	instance.unmount();
	const calls = api.get.mock.calls.length;
	await vi.advanceTimersByTimeAsync(31000);
	expect(api.get).toHaveBeenCalledTimes(calls);
});

it('does not render a previous resident’s late response after navigation', async () => {
	let resolve!: (value: unknown) => void;
	api.get.mockReturnValueOnce(new Promise(done => { resolve = done; }))
		.mockResolvedValueOnce({ volumes: [], can_write: true });
	const instance = view();
	await instance.rerender({ residentId: 'next', token: 'test', projectId: 'project' });
	await screen.findByText(t('volumes.empty'));
	resolve({ volumes: [row], can_write: true });
	await waitFor(() => expect(screen.queryByText(row.mount_path)).toBeNull());
});
