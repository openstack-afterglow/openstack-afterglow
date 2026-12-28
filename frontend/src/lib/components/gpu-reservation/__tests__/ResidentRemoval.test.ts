import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t as tl } from '$lib/i18n/ns/gpu-leave';
import { t } from '$lib/i18n/ns/gpu-protection';
import { auth } from '$lib/stores/auth';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import type { RemovalPreview } from '$lib/types/residentProtection';
import { residentRemovalStuck } from '$lib/utils/residentStatus';
import ResidentRemoval from '../ResidentRemoval.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm';
const initialAuth = get(auth);
const projects = [{ id: 'gpu', name: 'GPU lanes' }, { id: 'other', name: 'Other' }];
const resident: ResidentInstance = {
	resident_id: 'vm', name: 'lane-1', project_id: 'gpu', instance_id: 'server', management: 'managed',
	gpu_profile: 'H100', gpu_count: 1, status: 'ready', ready: true,
};
const snapshot = { id: 'snap-1', name: 'before-upgrade', size: 1000, status: 'available', created_at: '2026-12-20T01:00:00Z', automatic: false };
const seen: RemovalPreview = {
	project_id: 'gpu', confirmation_name: 'lane-1', can_delete_disk: true, kept_name: 'lane-1-boot-removed-20261226-11111111',
	boot_volume: { id: 'disk-1', name: 'lane-1-boot-3f2a', size_gb: 1000 }, snapshots: [snapshot],
	backups: [{ ...snapshot, id: 'backup-1', name: 'weekly' }],
	can_delete_instance: true, delete_blocker: null, local_disk: false,
};
let preview: RemovalPreview | null = seen;
const onchanged = vi.fn();
const keepText = () => t('removal.kept', { disk: 'lane-1-boot-3f2a', size: '1,000', project: 'GPU lanes' });

async function open(target = resident): Promise<ReturnType<typeof within>> {
	render(ResidentRemoval, { resident: target, projects, onchanged });
	return within(await screen.findByRole('dialog', { name: tl('delete.title', { name: 'lane-1' }) }));
}
const type = (dialog: ReturnType<typeof within>, name: string) => fireEvent.input(dialog.getByRole('textbox'), { target: { value: name } });
const button = (dialog: ReturnType<typeof within>, name: string) => dialog.getByRole('button', { name }) as HTMLButtonElement;

beforeEach(() => {
	vi.resetAllMocks();
	preview = seen;
	auth.set({ ...initialAuth, token: 'test', sessionId: 'session', projectId: 'gpu', availableProjects: projects, userId: 'manager' });
	api.get.mockImplementation(async () => { if (!preview) throw new ApiError(503, 'gpu_resident_disk_unavailable'); return preview; });
	api.post.mockImplementation(async (_path, body) => ({
		...resident, status: 'removing', removal: { delete_boot_disk: body.delete_boot_disk, boot_volume_id: 'disk-1', requested_at: '2026-12-26T00:00:00Z' },
	}));
});
afterEach(() => { cleanup(); auth.set(initialAuth); });

it('keeps the boot disk by default and says where it stays', async () => {
	const dialog = await open();
	await dialog.findByText(keepText());
	expect(dialog.getByText(t('removal.keptName', { name: seen.kept_name! }))).toBeTruthy();
	expect(dialog.getByText(t('removal.schedule', { snapshots: 1, backups: 1 }))).toBeTruthy();
	expect((dialog.getByRole('checkbox', { name: t('removal.deleteOption') }) as HTMLInputElement).checked).toBe(false);
	expect(button(dialog, t('removal.submitKeep')).disabled).toBe(true);
	await type(dialog, 'lane-1');
	await fireEvent.click(button(dialog, t('removal.submitKeep')));
	expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/delete`, { delete_boot_disk: false, confirmation: 'lane-1' }, 'test', 'gpu');
	expect(api.delete).not.toHaveBeenCalled();
	await screen.findByText(t('removal.startedKeep', { name: 'lane-1', disk: seen.kept_name! }));
	expect(screen.getByRole('link', { name: t('removal.openDisk') }).getAttribute('href')).toBe('/dashboard/volumes/disk-1');
	expect(screen.queryByRole('dialog')).toBeNull();
	expect(onchanged).toHaveBeenCalledOnce();
});

it('deletes the disk only after the option and the name, with exactly the snapshots that were shown', async () => {
	const dialog = await open();
	await dialog.findByText(keepText());
	await type(dialog, 'lane-1');
	await fireEvent.click(dialog.getByRole('checkbox', { name: t('removal.deleteOption') }));
	// A name that was typed for keeping the disk does not confirm its deletion.
	expect((dialog.getByRole('textbox') as HTMLInputElement).value).toBe('');
	expect(button(dialog, t('removal.submitDelete')).disabled).toBe(true);
	expect(dialog.queryByText(keepText())).toBeNull();
	expect(dialog.getByText(t('removal.deleteWarning', { disk: 'lane-1-boot-3f2a', size: '1,000' }))).toBeTruthy();
	expect(dialog.getByText(/before-upgrade/)).toBeTruthy();
	expect(dialog.getByText(t('removal.backupsKept', { count: 1 }))).toBeTruthy();
	await type(dialog, 'lane-1');
	await fireEvent.click(button(dialog, t('removal.submitDelete')));
	expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/delete`, {
		delete_boot_disk: true, confirmation: 'lane-1', boot_volume_id: 'disk-1', snapshot_ids: ['snap-1'],
	}, 'test', 'gpu');
	// Started, not finished: the disk still exists.
	await screen.findByText(t('removal.startedDelete', { name: 'lane-1' }));
	expect(screen.queryByRole('link')).toBeNull();
});

it('shows the disk again and withdraws the choice when it changed meanwhile', async () => {
	const dialog = await open();
	await dialog.findByText(keepText());
	await fireEvent.click(dialog.getByRole('checkbox', { name: t('removal.deleteOption') }));
	await type(dialog, 'lane-1');
	api.post.mockImplementationOnce(async () => {
		preview = { ...seen, snapshots: [snapshot, { ...snapshot, id: 'snap-2', name: 'made-meanwhile' }] };
		throw new ApiError(409, 'gpu_resident_removal_changed');
	});
	await fireEvent.click(button(dialog, t('removal.submitDelete')));
	await dialog.findByText(t('error.removalChanged'));
	await dialog.findByText(t('removal.schedule', { snapshots: 2, backups: 1 }));
	expect((dialog.getByRole('checkbox', { name: t('removal.deleteOption') }) as HTMLInputElement).checked).toBe(false);
	expect(button(dialog, t('removal.submitKeep')).disabled).toBe(true);
	expect(onchanged).not.toHaveBeenCalled();
});

it.each([
	['a disk that is not proven', { ...seen, can_delete_disk: false, boot_volume: null, kept_name: null, snapshots: [], backups: [] }, () => t('removal.unknownDisk')],
	['a disk that is also a data volume', { ...seen, can_delete_disk: false }, keepText],
	['a disk that could not be read', null, () => t('removal.loadFailed')],
])('never offers the deletion of %s', async (_case, answer, text) => {
	preview = answer;
	const dialog = await open();
	await dialog.findByText(text());
	expect(dialog.queryByRole('checkbox')).toBeNull();
	await type(dialog, 'lane-1');
	await fireEvent.click(button(dialog, t('removal.submitKeep')));
	expect(api.post.mock.calls[0]?.[1]).toEqual({ delete_boot_disk: false, confirmation: 'lane-1' });
});

it('names the project of a disk that is kept in another project instead of a dead link', async () => {
	auth.update(value => ({ ...value, projectId: 'other' }));
	const dialog = await open();
	await dialog.findByText(keepText());
	await type(dialog, 'lane-1');
	await fireEvent.click(button(dialog, t('removal.submitKeep')));
	await screen.findByText(t('removal.otherProject', { project: 'GPU lanes' }));
	expect(screen.queryByRole('link')).toBeNull();
});

it('says that a deletion the storage already has cannot be taken back', async () => {
	api.post.mockResolvedValueOnce({ ...resident, status: 'removing', removal: { delete_boot_disk: true, boot_volume_id: 'disk-1', requested_at: '2026-12-26T00:00:00Z' } });
	const dialog = await open();
	await dialog.findByText(keepText());
	await type(dialog, 'lane-1');
	await fireEvent.click(button(dialog, t('removal.submitKeep')));
	await screen.findByText(t('removal.alreadySent'));
	expect(screen.queryByText(t('removal.startedKeep', { name: 'lane-1', disk: seen.kept_name! }))).toBeNull();
});

it('lets the manager choose again only when the deletion keeps failing', () => {
	expect(residentRemovalStuck({ status: 'removing', last_error_code: 'gpu_resident_disk_delete_failed' })).toBe(true);
	expect(residentRemovalStuck({ status: 'removing', last_error_code: 'gpu_resident_disk_delete_pending' })).toBe(false);
	expect(residentRemovalStuck({ status: 'ready', last_error_code: 'gpu_resident_disk_delete_failed' })).toBe(false);
});

describe('an existing instance that Afterglow did not create', () => {
	const linked: ResidentInstance = { ...resident, management: 'linked' };

	it('is deleted with the typed name, and says whose permission counts', async () => {
		preview = { ...seen, can_delete_instance: true };
		const dialog = await open(linked);
		await dialog.findByText(keepText());
		expect(dialog.getByText(tl('delete.linked'))).toBeTruthy();
		expect(dialog.getByText(new RegExp(tl('delete.dataKept')))).toBeTruthy();
		expect(button(dialog, t('removal.submitKeep')).disabled).toBe(true);
		await type(dialog, 'lane-1');
		await fireEvent.click(button(dialog, t('removal.submitKeep')));
		expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/delete`, { delete_boot_disk: false, confirmation: 'lane-1' }, 'test', 'gpu');
	});

	it.each([
		['gpu_resident_delete_other_project', () => tl('error.delete_other_project')],
		['gpu_resident_delete_elsewhere', () => tl('error.delete_elsewhere')],
	])('is not deleted here because of %s', async (code, text) => {
		preview = { ...seen, can_delete_instance: false, delete_blocker: code };
		const dialog = await open(linked);
		await dialog.findByText(text());
		await type(dialog, 'lane-1');
		expect(button(dialog, t('removal.submitKeep')).disabled).toBe(true);
	});

	it('is not deleted while it cannot be read', async () => {
		preview = null;
		const dialog = await open(linked);
		await dialog.findByText(tl('delete.unread'));
		await type(dialog, 'lane-1');
		expect(button(dialog, t('removal.submitKeep')).disabled).toBe(true);
	});

	it('needs a separate agreement when the system disk is part of it', async () => {
		preview = { ...seen, can_delete_instance: true, local_disk: true, can_delete_disk: false, boot_volume: null, kept_name: null, snapshots: [], backups: [] };
		const dialog = await open(linked);
		await dialog.findByText(tl('delete.localDisk'));
		await type(dialog, 'lane-1');
		const submit = dialog.getAllByRole('button').at(-1) as HTMLButtonElement;
		expect(submit.disabled).toBe(true);
		await fireEvent.click(dialog.getByRole('checkbox', { name: tl('delete.acceptLocal') }));
		await type(dialog, 'lane-1');
		await fireEvent.click(submit);
		expect(api.post.mock.calls[0]?.[1]).toEqual({ delete_boot_disk: false, confirmation: 'lane-1', accept_local_disk: true });
	});
});
