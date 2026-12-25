import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/gpu-protection';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import type { ProtectionDetail, ProtectionEntry, ProtectionLane, ProtectionPlan, QuotaRow } from '$lib/types/residentProtection';
import ResidentProtection from '../ResidentProtection.svelte';
import ResidentProtectionOverview from '../ResidentProtectionOverview.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const base = '/api/v1/gpu-reservations/resident-protection';
const path = '/api/v1/gpu-reservations/resident-instances/vm/protection';
const lane: ProtectionLane = {
	enabled: true, keep_daily: 3, keep_weekly: 0, keep_monthly: 0, next_run_at: '2026-12-27T01:00:00Z', waiting: false, running: false,
	last_run_at: '2026-12-26T01:00:00Z', last_status: 'available', last_error_code: null,
};
const backup = { ...lane, keep_daily: 0, keep_weekly: 2 };
const options = { defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' } };
const off: ProtectionDetail = {
	...options, resident_id: 'vm', name: 'lane-1', project_id: 'gpu', status: 'ready', state: 'off', error_code: null, snapshot: null, backup: null,
	boot_volume: { id: 'disk-1', name: 'lane-1-boot', size_gb: 1000 }, snapshots: [], backups: [], points_available: true,
};
const on: ProtectionDetail = { ...off, state: 'on', snapshot: lane, backup };
const row: QuotaRow = { resource: 'gigabytes', limit: 50000, used: 22228, other_policies: 0, needed: 3000, spare: 1000, fits: true };
const plan: ProtectionPlan = { projects: [{ project_id: 'gpu', rows: [row], fits: true }], refused: [], fits: true };
const tooMany: ProtectionPlan = { ...plan, fits: false, projects: [{ project_id: 'gpu', fits: false, rows: [{ ...row, resource: 'backups', limit: 10, used: 0, needed: 12, spare: 1, fits: false }] }] };
let detail = off;
const show = () => render(ResidentProtection, { residentId: 'vm', token: 'test', projectId: 'gpu' });
const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const quotaText = () => t('plan.total', { resource: t('plan.gigabytes'), total: '26,228', limit: '50,000' });

beforeEach(() => {
	vi.resetAllMocks();
	detail = off;
	api.get.mockImplementation(async () => detail);
	api.post.mockImplementation(async () => plan);
	api.put.mockImplementation(async (_path, body) => ({ results: body.resident_ids.map((id: string) => ({ resident_id: id, name: id, error_code: null })) }));
	api.delete.mockResolvedValue({});
});
afterEach(cleanup);

it('turns protection on only with the consent and a quota that fits, starting from the proposed numbers', async () => {
	show();
	await screen.findByText(t('detail.off'));
	await fireEvent.click(button(t('detail.setUp')));
	const dialog = within(await screen.findByRole('dialog', { name: t('dialog.title') }));
	expect(dialog.getByRole<HTMLInputElement>('spinbutton', { name: new RegExp(t('form.snapshotDaily')) }).value).toBe('3');
	expect(dialog.getByRole<HTMLInputElement>('spinbutton', { name: new RegExp(t('form.backupWeekly')) }).value).toBe('2');
	expect(dialog.getByText(t('form.crashConsistent'))).toBeTruthy();
	expect(dialog.getByText(t('form.fullBackups'))).toBeTruthy();
	await dialog.findByText(quotaText());
	const save = dialog.getByRole<HTMLButtonElement>('button', { name: t('dialog.save') });
	const consent = dialog.getByRole<HTMLInputElement>('checkbox', { name: t('form.consent') });
	expect(consent.checked).toBe(false);
	expect(save.disabled).toBe(true);
	await fireEvent.click(consent);
	expect(save.disabled).toBe(false);

	// A changed number is not covered by the plan that is shown.
	api.post.mockImplementation(async () => tooMany);
	await fireEvent.input(dialog.getByRole('spinbutton', { name: new RegExp(t('form.backupWeekly')) }), { target: { value: '12' } });
	expect(save.disabled).toBe(true);
	await dialog.findByText(t('error.quota'));
	expect(save.disabled).toBe(true);

	api.post.mockImplementation(async () => plan);
	await fireEvent.input(dialog.getByRole('spinbutton', { name: new RegExp(t('form.backupWeekly')) }), { target: { value: '1' } });
	await waitFor(() => expect(save.disabled).toBe(false));
	detail = on;
	await fireEvent.click(save);
	expect(api.put).toHaveBeenCalledExactlyOnceWith(base, { resident_ids: ['vm'], snapshot_daily: 3, backup_weekly: 1, force: true, enabled: true }, 'test', 'gpu');
	await screen.findByText(t('state.on'));
	expect(screen.queryByRole('dialog')).toBeNull();
});

it('does not allow turning on when the quota cannot be checked, or when the server refuses it', async () => {
	api.post.mockRejectedValue(new ApiError(503, 'gpu_resident_protection_quota_unavailable'));
	show();
	await screen.findByText(t('detail.off'));
	await fireEvent.click(button(t('detail.setUp')));
	const dialog = within(await screen.findByRole('dialog'));
	await fireEvent.click(dialog.getByRole('checkbox', { name: t('form.consent') }));
	await dialog.findByText(t('error.quotaUnavailable'));
	const save = dialog.getByRole<HTMLButtonElement>('button', { name: t('dialog.save') });
	expect(save.disabled).toBe(true);
	api.post.mockImplementation(async () => plan);
	await fireEvent.click(dialog.getByRole('button', { name: tc('autoRefresh.refreshNow') }));
	await waitFor(() => expect(save.disabled).toBe(false));
	api.put.mockRejectedValueOnce(new ApiError(409, 'gpu_resident_protection_quota'));
	await fireEvent.click(save);
	await dialog.findByText(t('error.quota'));
});

it('says that the backup account of the operator is missing, before and after turning on', async () => {
	api.post.mockRejectedValue(new ApiError(503, 'gpu_resident_protection_account'));
	detail = { ...on, error_code: 'account', snapshot: { ...lane, last_run_at: null, last_status: 'error', last_error_code: 'account', waiting: true } };
	show();
	await screen.findByText(t('error.account'));
	await fireEvent.click(button(t('detail.change')));
	const dialog = within(await screen.findByRole('dialog'));
	await dialog.findByText(t('error.account'));
	expect(dialog.queryByText(t('error.quotaUnavailable'))).toBeNull();
});

it('shows the schedule, the last result, a quota failure and the recovery points', async () => {
	detail = {
		...on, error_code: 'quota', backup: { ...backup, last_status: 'error', last_error_code: 'quota' },
		snapshots: [{ id: 's1', name: 'auto-daily', size: 1000, status: 'available', created_at: '2026-12-26T01:00:00Z', automatic: true }],
		backups: [{ id: 'b1', name: 'auto-weekly', size: 1000, status: 'available', created_at: '2026-12-22T01:00:00Z', automatic: true, incremental: false }],
	};
	show();
	await screen.findByText(t('error.runQuota'));
	expect(screen.getByText(t('lane.keepDaily', { count: 3 }))).toBeTruthy();
	expect(screen.getByText(t('lane.keepWeekly', { count: 2 }))).toBeTruthy();
	expect(screen.getByText('auto-daily')).toBeTruthy();
	expect(screen.getByText(new RegExp(t('points.full')))).toBeTruthy();
	expect(screen.getByRole('link', { name: t('restore.openBackups') }).getAttribute('href')).toBe('/dashboard/volumes/backups?volume=disk-1');
	expect(screen.getByRole('link', { name: t('restore.openVolume') }).getAttribute('href')).toBe('/dashboard/volumes/disk-1');
});

it('pauses with the same retention, resumes, and turns off after a confirmation', async () => {
	detail = on;
	render(ConfirmDialog);
	show();
	await fireEvent.click(await screen.findByRole('button', { name: t('detail.pause') }));
	await waitFor(() => expect(api.put).toHaveBeenCalledWith(base, { resident_ids: ['vm'], snapshot_daily: 3, backup_weekly: 2, force: true, enabled: false }, 'test', 'gpu'));
	detail = { ...on, state: 'paused', snapshot: { ...lane, enabled: false }, backup: { ...backup, enabled: false } };
	await waitFor(() => expect(button(t('detail.pause')).disabled).toBe(false));
	cleanup();
	render(ConfirmDialog);
	show();
	await fireEvent.click(await screen.findByRole('button', { name: t('detail.resume') }));
	await waitFor(() => expect(api.put.mock.calls.at(-1)?.[1].enabled).toBe(true));
	await waitFor(() => expect(button(t('detail.turnOff')).disabled).toBe(false));
	await fireEvent.click(button(t('detail.turnOff')));
	expect(api.delete).not.toHaveBeenCalled();
	await fireEvent.click(await screen.findByRole('button', { name: tc('actions.confirm') }));
	await waitFor(() => expect(api.delete).toHaveBeenCalledExactlyOnceWith(path, 'test', 'gpu'));
});

it('keeps the schedule visible when the storage cannot be read, and leaves other tiers to the volume pages', async () => {
	detail = { ...on, snapshot: { ...lane, keep_monthly: 1 }, boot_volume: null, points_available: false };
	show();
	await screen.findByText(t('points.unavailable'));
	expect(screen.getByText(t('state.on'))).toBeTruthy();
	expect(screen.getByText(t('detail.custom'))).toBeTruthy();
	expect(screen.queryByRole('button', { name: t('detail.pause') })).toBeNull();
	expect(screen.queryByText(t('points.none'))).toBeNull();
});

it('shows why the choice made at creation did not start', async () => {
	detail = { ...off, state: 'failed', error_code: 'quota' };
	show();
	await screen.findByText(new RegExp(t('error.runQuota').slice(0, 20)));
	expect(button(t('detail.setUp'))).toBeTruthy();
});

it('applies one policy to several instances and names the ones that were not saved', async () => {
	const residents = ['lane-1', 'lane-2', 'lane-3', 'linked'].map(id => ({
		resident_id: id, name: id, project_id: 'gpu', gpu_profile: 'H100', gpu_count: 1, status: 'ready', ready: true,
		management: id === 'linked' ? 'linked' : 'managed',
	} as ResidentInstance));
	const entry = (id: string): ProtectionEntry => ({ resident_id: id, name: id, project_id: 'gpu', status: id === 'lane-3' ? 'removing' : 'ready', state: 'off', error_code: null, snapshot: null, backup: null });
	api.get.mockImplementation(async () => ({ ...options, residents: ['lane-1', 'lane-2', 'lane-3'].map(entry) }));
	render(ResidentProtectionOverview, { residents, projects: [{ id: 'gpu', name: 'GPU lanes' }], token: 'test', projectId: 'gpu' });
	// Nothing is turned on by looking at it.
	expect(await screen.findAllByText(t('state.off'))).toHaveLength(3);
	expect(screen.queryByText('linked')).toBeNull();
	expect(button(t('overview.setSelected', { count: 0 })).disabled).toBe(true);
	await fireEvent.click(screen.getByRole('checkbox', { name: t('overview.selectAll') }));
	await fireEvent.click(button(t('overview.setSelected', { count: 2 })));
	const dialog = within(await screen.findByRole('dialog'));
	expect(dialog.getByText(t('dialog.targets', { count: 2, names: 'lane-1, lane-2' }))).toBeTruthy();
	await dialog.findByText(quotaText());
	await fireEvent.click(dialog.getByRole('checkbox', { name: t('form.consent') }));
	api.put.mockResolvedValueOnce({ results: [
		{ resident_id: 'lane-1', name: 'lane-1', error_code: null },
		{ resident_id: 'lane-2', name: 'lane-2', error_code: 'gpu_resident_protection_unavailable' },
	] });
	await fireEvent.click(dialog.getByRole('button', { name: t('dialog.save') }));
	await dialog.findByText(`lane-2: ${t('error.diskUnavailable')}`);
	expect(api.put.mock.calls[0]?.[1]).toEqual({ resident_ids: ['lane-1', 'lane-2'], snapshot_daily: 3, backup_weekly: 2, force: true, enabled: true });
	expect(screen.queryByRole('dialog')).not.toBeNull();
});
