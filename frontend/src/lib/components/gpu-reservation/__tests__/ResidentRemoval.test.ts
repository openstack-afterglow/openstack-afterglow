import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-protection';
import { auth } from '$lib/stores/auth';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import type { RemovalPreview } from '$lib/types/residentProtection';
import { residentRemovalStuck } from '$lib/utils/residentStatus';
import ResidentRemoval from '../ResidentRemoval.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), delete: vi.fn() }));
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
};
let preview: RemovalPreview | null = seen;
const onchanged = vi.fn();
const keepText = () => t('removal.kept', { disk: 'lane-1-boot-3f2a', size: '1,000', project: 'GPU lanes' });

async function open(): Promise<ReturnType<typeof within>> {
	render(ResidentRemoval, { resident, projects, onchanged });
	return within(await screen.findByRole('dialog', { name: t('removal.title', { name: 'lane-1' }) }));
}
const type = (dialog: ReturnType<typeof within>, name: string) => fireEvent.input(dialog.getByRole('textbox'), { target: { value: name } });
const button = (dialog: ReturnType<typeof within>, name: string) => dialog.getByRole('button', { name }) as HTMLButtonElement;

beforeEach(() => {
	vi.resetAllMocks();
	preview = seen;
	auth.set({ ...initialAuth, token: 'test', sessionId: 'session', projectId: 'gpu', availableProjects: projects, userId: 'manager' });
	api.get.mockImplementation(async () => { if (!preview) throw new ApiError(503, 'gpu_resident_disk_unavailable'); return preview; });
	api.delete.mockImplementation(async (_path, _token, _project, { jsonBody }) => ({
		...resident, status: 'removing', removal: { delete_boot_disk: jsonBody.delete_boot_disk, boot_volume_id: 'disk-1', requested_at: '2026-12-26T00:00:00Z' },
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
	expect(api.delete).toHaveBeenCalledExactlyOnceWith(path, 'test', 'gpu', { jsonBody: { delete_boot_disk: false } });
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
	expect(api.delete).toHaveBeenCalledExactlyOnceWith(path, 'test', 'gpu', { jsonBody: {
		delete_boot_disk: true, confirmation: 'lane-1', boot_volume_id: 'disk-1', snapshot_ids: ['snap-1'],
	} });
	// Started, not finished: the disk still exists.
	await screen.findByText(t('removal.startedDelete', { name: 'lane-1' }));
	expect(screen.queryByRole('link')).toBeNull();
});

it('shows the disk again and withdraws the choice when it changed meanwhile', async () => {
	const dialog = await open();
	await dialog.findByText(keepText());
	await fireEvent.click(dialog.getByRole('checkbox', { name: t('removal.deleteOption') }));
	await type(dialog, 'lane-1');
	api.delete.mockImplementationOnce(async () => {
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
	expect(api.delete.mock.calls[0]?.[3]).toEqual({ jsonBody: { delete_boot_disk: false } });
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
	api.delete.mockResolvedValueOnce({ ...resident, status: 'removing', removal: { delete_boot_disk: true, boot_volume_id: 'disk-1', requested_at: '2026-12-26T00:00:00Z' } });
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
