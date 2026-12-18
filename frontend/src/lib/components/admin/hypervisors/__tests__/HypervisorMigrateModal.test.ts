import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import HypervisorMigrateModal from '../HypervisorMigrateModal.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
const toast = vi.hoisted(() => ({ warning: vi.fn(), success: vi.fn(), error: vi.fn(), info: vi.fn() }));
vi.mock('$lib/api/client', async () => ({ api, ApiError: (await vi.importActual<typeof import('$lib/api/errors')>('$lib/api/errors')).ApiError }));
vi.mock('$lib/stores/toast', () => ({ toast }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'admin-token', projectId: 'admin-project' }) }));

beforeEach(() => {
	initLocale('en');
	api.get.mockReset().mockResolvedValue([{ name: 'compute-2', cpu_model: 'Broadwell-IBRS' }]);
	api.post.mockReset();
	toast.warning.mockReset();
});

async function submitLive(response: unknown) {
	api.post.mockResolvedValueOnce(response);
	const onMigrated = vi.fn();
	render(HypervisorMigrateModal, { open: true, serverId: 'vm-1', serverName: 'vm', type: 'live', onMigrated });
	await waitFor(() => expect(api.get).toHaveBeenCalled());
	const buttons = screen.getAllByRole('button');
	await fireEvent.click(buttons[buttons.length - 1]);
	await waitFor(() => expect(onMigrated).toHaveBeenCalledOnce());
}

describe('hypervisor live migration dialog', () => {
	it('warns when the server switched a live request to cold migration across CPU models', async () => {
		await submitLive({ status: 'migrating', mode: 'cold', host: 'compute-5', reason: 'cpu_model_mismatch' });
		expect(api.post).toHaveBeenCalledWith('/api/v1/admin/instances/vm-1/live-migrate', { host: null, block_migration: 'auto' }, 'admin-token', 'admin-project');
		expect(toast.warning).toHaveBeenCalledOnce();
		expect(toast.warning.mock.calls[0][0]).toContain('compute-5');
	});

	it('stays silent for a real live migration', async () => {
		await submitLive({ status: 'migrating', mode: 'live', host: 'compute-2', reason: null });
		expect(toast.warning).not.toHaveBeenCalled();
	});
});
