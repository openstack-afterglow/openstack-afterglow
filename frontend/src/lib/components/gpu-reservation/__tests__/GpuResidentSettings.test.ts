import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { t as tc } from '$lib/i18n/ns/common';
import { t as te } from '$lib/i18n/ns/gpu-external';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { auth, authReady } from '$lib/stores/auth';
import type { ResidentSettings } from '$lib/types/gpuReservation';
import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
import GpuResidentSettings from '../GpuResidentSettings.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({ api: mocks }));
vi.mock('$lib/api/mutations', () => ({ apiMut: async (_label: string, change: () => Promise<unknown>) => change() }));

const initialAuth = get(auth);
const base = '/api/v1/gpu-reservations/resident-instances/resident-one';
const row: ResidentSettings = {
	resident_id: 'resident-one', name: 'Lab station', management: 'external', status: 'ready',
	gpu_device_limit_enabled: false, reboot_allowed: false, capabilities: { power: false },
	guest_tools: { state: 'checksum', retry_at: 1800000000 },
};

beforeEach(() => {
	auth.set({ ...initialAuth, token: 'test', userId: 'manager', sessionId: 'session', projectId: 'alpha', domainId: 'domain' });
	authReady.set(true);
	mocks.get.mockReset().mockResolvedValue(row);
	mocks.put.mockReset().mockResolvedValue({});
});
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); });

it('loads one server, saves its display name, and shows guest tools and external policy', async () => {
	render(GpuResidentSettings, { residentId: row.resident_id });
	const name = await screen.findByRole('textbox', { name: tr('resident.name') });
	expect(mocks.get).toHaveBeenCalledExactlyOnceWith(`${base}/settings`, 'test', 'alpha', expect.objectContaining({ refresh: true }));
	expect(screen.getByText(t('tools.checksum'))).toBeTruthy();
	expect(screen.getByText(te('reboot.off'))).toBeTruthy();
	expect((screen.getByRole('button', { name: `${t('power.change')}: ${row.name}` }) as HTMLButtonElement).disabled).toBe(true);
	mocks.put.mockResolvedValueOnce({ name: 'New name' });
	await fireEvent.input(name, { target: { value: 'New name' } });
	await fireEvent.click(screen.getByRole('button', { name: tr('resident.rename') }));
	expect(mocks.put).toHaveBeenCalledExactlyOnceWith(`${base}/display-name`, { name: 'New name' }, 'test', 'alpha');
	await screen.findByText('New name');
	await fireEvent.click(screen.getByRole('button', { name: te('reboot.allow') }));
	const modal = within(await screen.findByRole('dialog', { name: te('reboot.allowTitle', { name: 'New name' }) }));
	await fireEvent.input(modal.getByRole('textbox'), { target: { value: 'New name' } });
	await fireEvent.click(modal.getByRole('button', { name: te('reboot.allow') }));
	await screen.findByText(te('reboot.stateOn'));
	expect(mocks.put).toHaveBeenLastCalledWith('/api/v1/gpu-reservations/external-servers/resident-one/reboot-setting',
		{ allowed: true, confirmation: 'New name' }, 'test', 'alpha');
});

it('cannot reach settings after the API denies permission', async () => {
	mocks.get.mockRejectedValue(new Error('403'));
	render(GpuResidentSettings, { residentId: row.resident_id });
	await screen.findByText(t('settings.unavailable'));
	expect(screen.queryByRole('textbox')).toBeNull();
	expect(screen.queryByRole('button', { name: te('reboot.allow') })).toBeNull();
	expect(mocks.put).not.toHaveBeenCalled();
});

it('does not show a response from a previous private scope', async () => {
	const pending = Promise.withResolvers<ResidentSettings>();
	mocks.get.mockReturnValueOnce(pending.promise).mockRejectedValueOnce(new Error('404'));
	render(GpuResidentSettings, { residentId: row.resident_id });
	await waitFor(() => expect(mocks.get).toHaveBeenCalledOnce());
	auth.update((current) => ({ ...current, projectId: 'beta', domainId: 'other' }));
	authReady.set(true); // The new scope has been verified again.
	await screen.findByText(t('settings.unavailable'));
	pending.resolve(row);
	await pending.promise;
	expect(screen.queryByRole('textbox')).toBeNull();
});


it('only offers external restart policy for external servers; confirms enabling GPU limits', async () => {
	mocks.get.mockResolvedValueOnce({ ...row, management: 'managed', reboot_allowed: null, capabilities: { power: true } });
	mocks.put.mockImplementation(async (_path, body) => ({ gpu_device_limit_enabled: body.enabled }));
	render(GpuResidentSettings, { residentId: row.resident_id });
	render(ConfirmDialog);
	const enable = await screen.findByRole('button', { name: t('deviceLimit.turnOn') });
	expect(screen.queryByRole('button', { name: te('reboot.allow') })).toBeNull();
	expect((screen.getByRole('button', { name: `${t('power.change')}: ${row.name}` }) as HTMLButtonElement).disabled).toBe(false);
	await fireEvent.click(enable);
	let dialog = within(await screen.findByRole('dialog', { name: t('deviceLimit.confirmEnable') }));
	await fireEvent.click(dialog.getByRole('button', { name: tc('actions.cancel') }));
	expect(mocks.put).not.toHaveBeenCalled();
	await fireEvent.click(enable);
	dialog = within(await screen.findByRole('dialog', { name: t('deviceLimit.confirmEnable') }));
	await fireEvent.click(dialog.getByRole('button', { name: t('deviceLimit.turnOn') }));
	const disable = await screen.findByRole('button', { name: t('deviceLimit.turnOff') });
	expect(mocks.put).toHaveBeenCalledWith(`${base}/gpu-device-limit`, { enabled: true, confirm_active_bookings: true }, 'test', 'alpha');
	await fireEvent.click(disable);
	await screen.findByRole('button', { name: t('deviceLimit.turnOn') });
	expect(mocks.put).toHaveBeenLastCalledWith(`${base}/gpu-device-limit`, { enabled: false }, 'test', 'alpha');
});

it('shows confirmed resource limits, refuses invalid shares and confirms before turning them on', async () => {
	const limits = { enabled: false, cpu_percent: 100, memory_percent: 90, tasks_per_gpu: 8192 };
	mocks.get.mockResolvedValueOnce({ ...row, resource_limits: limits, resource_limit_status: { active: 1, enforced: 0, unknown: 1, reasons: [] } });
	mocks.put.mockImplementation(async (_path, { confirm_active_bookings: _confirmed, ...body }) => ({ resource_limits: body }));
	render(GpuResidentSettings, { residentId: row.resident_id });
	render(ConfirmDialog);
	const enable = await screen.findByRole('button', { name: t('resourceLimit.turnOn') }) as HTMLButtonElement;
	expect(screen.getByText(t('resourceLimit.disabled'))).toBeTruthy();
	const memory = screen.getByRole('textbox', { name: t('resourceLimit.memory') });
	await fireEvent.input(memory, { target: { value: '5' } });
	expect(enable.disabled).toBe(true);
	expect(screen.getByText(t('resourceLimit.invalid'))).toBeTruthy();
	await fireEvent.input(memory, { target: { value: '80' } });
	await fireEvent.click(enable);
	const dialog = within(await screen.findByRole('dialog', { name: t('resourceLimit.confirm') }));
	expect(mocks.put).not.toHaveBeenCalled();
	await fireEvent.click(dialog.getByRole('button', { name: t('resourceLimit.turnOn') }));
	const disable = await screen.findByRole('button', { name: t('resourceLimit.turnOff') });
	expect(mocks.put).toHaveBeenCalledWith(`${base}/resource-limits`,
		{ ...limits, enabled: true, memory_percent: 80, confirm_active_bookings: true }, 'test', 'alpha');
	expect(screen.getByText(t('resourceLimit.unknown'))).toBeTruthy();
	await fireEvent.click(disable);
	await screen.findByRole('button', { name: t('resourceLimit.turnOn') });
	expect(mocks.put).toHaveBeenLastCalledWith(`${base}/resource-limits`, { ...limits, memory_percent: 80 }, 'test', 'alpha');
});
