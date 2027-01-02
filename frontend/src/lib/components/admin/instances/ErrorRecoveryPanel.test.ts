import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type * as SvelteStore from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { initLocale } from '$lib/i18n/runtime.svelte';
import type { ErrorRecoveryItem, ErrorRecoveryList, RecoveryResult } from '$lib/types/adminInstance';
import ErrorRecoveryPanel from './ErrorRecoveryPanel.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', async () => ({
	api, ApiError: (await vi.importActual<{ ApiError: typeof ApiError }>('$lib/api/errors')).ApiError,
}));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await vi.importActual<typeof SvelteStore>('svelte/store');
	return { auth: writable({ token: 'test-token', projectId: 'current-project', userId: 'admin-user' }) };
});

const listPath = '/api/v1/admin/instance-recovery/errors';
function item(id: string, overrides: Partial<ErrorRecoveryItem> = {}): ErrorRecoveryItem {
	return {
		id, name: `vm-${id}`, project_id: 'project-1', compute_host: 'compute-1', fault: null,
		scenario: 'generic_error', scenario_description: 'Native description',
		auto_executable: true, plan_fingerprint: id.padEnd(64, '0').slice(0, 64),
		failed_checks: [], steps: [], last_attempt: null, ...overrides,
	};
}
const gpu = item('gpu', {
	scenario: 'gpu_unavailable', auto_executable: false, plan_fingerprint: null,
	failed_checks: [{ key: 'gpu_allocation_retained', label: 'native', detail: 'No GPU allocation' }],
});
const list: ErrorRecoveryList = { items: [item('a'), item('b'), gpu], truncated: false, history_available: true };
const recovered = { executed: true, recovered: true, unconfirmed_action: null, observation_terminal: true, observed_status: 'ACTIVE' } as RecoveryResult;

async function expand() {
	const panel = screen.getByTestId('error-recovery-panel') as HTMLDetailsElement;
	panel.open = true;
	await fireEvent(panel, new Event('toggle'));
	await screen.findByText('3 in ERROR · 2 recoverable automatically · 1 manual');
	return panel;
}

beforeEach(() => {
	initLocale('en');
	api.get.mockReset().mockResolvedValue(list);
	api.post.mockReset();
});

describe('ERROR instance recovery panel', () => {
	it('diagnoses only when expanded and keeps GPU-blocked servers manual', async () => {
		render(ErrorRecoveryPanel, { onInspect: vi.fn() });
		expect(api.get).not.toHaveBeenCalled();
		await expand();
		expect(api.get).toHaveBeenCalledWith(listPath, 'test-token', 'current-project', expect.objectContaining({ cache: 'no-store' }));
		const rows = screen.getAllByTestId('error-recovery-item');
		expect(within(rows[2]).getByText('Manual action')).toBeTruthy();
		expect(within(rows[2]).getByText('GPU device allocation retained')).toBeTruthy();
		expect(within(rows[2]).getByText(/No GPU allocation/)).toBeTruthy();
	});

	it('runs only executable plans sequentially after acknowledgement and tracks each outcome', async () => {
		const onChanged = vi.fn();
		render(ErrorRecoveryPanel, { onInspect: vi.fn(), onChanged });
		await expand();
		const run = screen.getByRole('button', { name: 'Recover 2 automatically' });
		expect((run as HTMLButtonElement).disabled).toBe(true);
		api.post
			.mockResolvedValueOnce(recovered)
			.mockRejectedValueOnce(new ApiError(409, 'changed', 'RECOVERY_PLAN_CHANGED'));
		await fireEvent.click(screen.getByRole('checkbox'));
		await fireEvent.click(run);
		await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
		expect(api.post.mock.calls.map(call => [call[0], call[1]])).toEqual([
			['/api/v1/admin/instances/a/recover', { plan_fingerprint: list.items[0].plan_fingerprint }],
			['/api/v1/admin/instances/b/recover', { plan_fingerprint: list.items[1].plan_fingerprint }],
		]);
		const rows = screen.getAllByTestId('error-recovery-item');
		expect(within(rows[0]).getByText('Recovered')).toBeTruthy();
		expect(within(rows[1]).getByText('Plan changed · skipped')).toBeTruthy();
		expect(within(rows[2]).queryByText('Pending')).toBeNull();
	});

	it('shows recorded recovery attempts per instance', async () => {
		render(ErrorRecoveryPanel, { onInspect: vi.fn() });
		await expand();
		api.get.mockResolvedValueOnce({ items: [{
			created_at: '2026-12-18T01:02:03+00:00', status: 'failed', username: 'operator', scenario: 'volume_stuck',
			executed: true, recovered: false, observed_status: 'ERROR', steps: [],
		}] });
		const row = screen.getAllByTestId('error-recovery-item')[0];
		await fireEvent.click(within(row).getByRole('button', { name: 'Recovery history' }));
		expect(await within(row).findByText('Last recovery failed')).toBeTruthy();
		expect(api.get).toHaveBeenLastCalledWith('/api/v1/admin/instances/a/recovery-history', 'test-token', 'current-project', expect.anything());
		expect(within(row).getByText(/operator/)).toBeTruthy();
	});
});
