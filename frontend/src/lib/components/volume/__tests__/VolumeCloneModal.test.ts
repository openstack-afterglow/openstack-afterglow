import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/volume';
import type { Volume } from '$lib/types/volume';
import VolumeCloneModal from '../VolumeCloneModal.svelte';

const { api, ApiError } = vi.hoisted(() => {
	class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }
	return { api: { post: vi.fn() }, ApiError };
});
vi.mock('$lib/api/client', () => ({ api, ApiError }));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return { auth: writable({ token: 'test', projectId: 'mine' }), canWrite: writable(true) };
});
const volume: Volume = { id: 'source', name: 'data', status: 'available', size: 50, volume_type: 'ceph', attachments: [] };
const view = (over: Partial<Volume> = {}) => {
	const props = { volume: { ...volume, ...over }, projectId: 'mine', onclose: vi.fn(), onsuccess: vi.fn() };
	return { ...render(VolumeCloneModal, props), props };
};
const submit = () => screen.getByRole('button', { name: t('cloneModal.submit') }) as HTMLButtonElement;

beforeEach(() => { api.post.mockReset().mockResolvedValue({ ...volume, id: 'copy', name: 'data-copy', status: 'creating' }); });
afterEach(cleanup);

it('clones with a suggested name and at least the size of the source', async () => {
	const { props } = view();
	const [name, size] = screen.getAllByRole('textbox') as HTMLInputElement[];
	expect([name.value, size.value]).toEqual(['data-copy', '50']);
	await fireEvent.input(size, { target: { value: '49' } });
	expect(submit().disabled).toBe(true);
	await fireEvent.input(size, { target: { value: '60' } });
	await fireEvent.click(submit());
	expect(api.post).toHaveBeenCalledWith('/api/v1/volumes/source/clone', { name: 'data-copy', size_gb: 60, allow_in_use: false }, 'test', 'mine', { replayOnUnauthorized: false });
	await waitFor(() => expect(props.onsuccess).toHaveBeenCalledOnce());
});

it('asks before it copies a volume in use', async () => {
	view({ status: 'in-use' });
	expect(screen.getByText(t('cloneModal.inUse'))).toBeTruthy();
	expect(submit().disabled).toBe(true);
	await fireEvent.click(screen.getByRole('checkbox'));
	await fireEvent.click(submit());
	expect(api.post.mock.calls[0][1]).toMatchObject({ allow_in_use: true });
});

it('offers nothing in another state', () => {
	view({ status: 'extending' });
	expect(screen.getByText(t('cloneModal.state'))).toBeTruthy();
	expect(submit().disabled).toBe(true);
});

it.each([
	[409, 'volume_clone_quota', 'quota'], [503, 'volume_clone_quota_unavailable', 'quotaUnavailable'], [502, 'volume_clone_unconfirmed', 'unconfirmed'],
	[409, 'volume_clone_state', 'state'], [500, 'anything', 'unconfirmed'], [403, 'volume_clone_refused', 'failed'],
] as const)('explains %s %s', async (status, code, key) => {
	api.post.mockRejectedValueOnce(new ApiError(status, code));
	const { props } = view();
	await fireEvent.click(submit());
	await screen.findByText(t(`cloneModal.${key}`));
	expect(props.onsuccess).not.toHaveBeenCalled();
	expect(submit().disabled).toBe(false);
});
