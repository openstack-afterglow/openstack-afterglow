import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { t as tc } from '$lib/i18n/ns/common';
import { t as tl } from '$lib/i18n/ns/gpu-leave';
import { t as to } from '$lib/i18n/ns/gpu-operations';
import { t as tp } from '$lib/i18n/ns/gpu-protection';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import type { ResidentStatus } from '$lib/types/gpuReservation';
import GpuResidentManager from '../GpuResidentManager.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError: class ApiError extends Error {}, getBaseUrl: () => 'http://localhost:8000' }));
vi.hoisted(() => {
	// Desktop width: the table is shown instead of the cards.
	vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
});

const endpoint = '/api/v1/gpu-reservations/resident-instances';
const initialAuth = get(auth);
const at = (ms: number) => new Date(Date.now() + ms).toISOString();
const HOUR = 3_600_000;
const lane = (values: Partial<ResidentStatus> = {}): ResidentStatus => ({
	resident_id: 'resident-one', name: 'Lab station', project_id: 'alpha', instance_id: 'server-one', management: 'managed',
	gpu_profile: 'H100', gpu_count: 2, status: 'ready', ready: true, floating_ip: '203.0.113.4', last_error_code: null,
	phase: 'ready', created_at: at(-24 * HOUR), changed_at: at(-1000), check: { checked_at: at(-10_000), state: 'current' }, ssh: 'ok',
	fixed_ip: '10.0.0.4', access_mode: 'public', bookings: { current: [], next: null, count: 0 }, resize: null,
	volumes: { total: 0, working: 0, failed: 0 }, vpn: { enabled: false, gateway: null, last_error_code: null }, ...values,
});
let rows: ResidentStatus[];
let failing: boolean;

beforeEach(() => {
	rows = [lane()];
	failing = false;
	mocks.get.mockReset().mockImplementation(async (path: string) => {
		if (path === `${endpoint}/status`) {
			if (failing) throw new Error('offline');
			return { observed_at: at(0), residents: rows };
		}
		if (path.includes('/resident-metrics')) return { lanes: [{ resident_id: 'resident-one', metrics: { gpu_util: { series: [{ ts: Date.now() / 1000, value: 42 }] } } }] };
		if (path.endsWith('/resident-protection')) return { defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' }, residents: [] };
		if (path.endsWith('/resident-packages')) return { instances: [], max_packages: 32 };
		if (path.endsWith('/removal')) return {
			project_id: 'alpha', confirmation_name: 'Lab station', can_delete_disk: true, kept_name: 'Lab station-boot-removed-20261225-disk',
			boot_volume: { id: 'disk', name: 'Lab station-boot-3f2a', size_gb: 1000 }, snapshots: [], backups: [],
		};
		if (path.endsWith('/disconnect')) return new Promise(() => {});
		if (path.endsWith('/disconnect/status')) return { state: 'done', error_code: null, name: 'Lab station', step: null, report: null, abandoned: false };
		throw new Error(`Unexpected path ${path}`);
	});
	mocks.delete.mockReset().mockResolvedValue({});
	mocks.post.mockReset().mockResolvedValue({});
	auth.set({ ...initialAuth, token: 'access', sessionId: 'login', projectId: 'alpha', availableProjects: [{ id: 'alpha', name: 'Research' }], userId: 'manager', identityDomainId: 'home', domainId: 'domain' });
	authReady.set(true);
	logoutInProgress.set(false);
	projectSwitching.set(false);
});
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); });

const open = (props: Record<string, unknown> = {}) => render(GpuResidentManager, { residents: [], canManage: true, onchanged: vi.fn(), ...props });
async function rowOf(name: string) {
	const table = within(screen.getByRole('table', { name: tr('resident.title') }));
	return within((await table.findByRole('rowheader', { name: new RegExp(name) })).closest('tr')!);
}

describe('resident GPU manager', () => {
	it('neither renders nor asks anything for a non-manager', () => {
		const { container } = open({ canManage: false });
		expect(container.textContent!.trim()).toBe('');
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('shows what is really happening to a healthy instance', async () => {
		rows = [lane({
			bookings: {
				current: [{ reservation_id: 'a', user: 'kim', status: 'active', gpu_indices: null, starts_at: at(-HOUR), ends_at: at(HOUR) }],
				next: { reservation_id: 'b', user: 'lee', status: 'scheduled', gpu_indices: null, starts_at: at(2 * HOUR), ends_at: at(3 * HOUR) }, count: 2,
			},
			volumes: { total: 2, working: 1, failed: 0 }, vpn: { enabled: true, gateway: 'ready', last_error_code: null },
		})];
		open();
		const row = await rowOf('Lab station');
		for (const text of [`${t('column.project')}: Research`, '203.0.113.4', tr('resident.status.ready'), to('ssh.ok'), to('access.public'), to('work.volumes', { count: 2 }), to('work.volumesWorking', { count: 1 }), to('work.vpnReady')]) {
			expect(row.getByText(text), text).toBeTruthy();
		}
		expect(row.getByText(/kim/)).toBeTruthy();
		expect(row.getByText(/lee/)).toBeTruthy();
		expect(await row.findByText(/^GPU .*42/)).toBeTruthy();
		expect(row.getByRole('link', { name: 'Lab station' }).getAttribute('href')).toBe('/dashboard/compute/gpu-reservations/resident/resident-one');
	});

	it('changes power policy directly from a row even with an active booking', async () => {
		const power = { mode: 'resident', state: 'on', failed: false, kept_on: null } as const;
		rows = [lane({ capabilities: { power: true }, power, bookings: {
			current: [{ reservation_id: 'a', user: 'kim', status: 'active', gpu_indices: null, starts_at: at(-HOUR), ends_at: at(HOUR) }],
			next: null, count: 1,
		} })];
		mocks.put.mockReset().mockImplementation(async () => {
			const result = { ...power, mode: 'on_demand' as const };
			rows = [{ ...rows[0], power: result }];
			return result;
		});
		const onchanged = vi.fn();
		open({ onchanged });
		render(ConfirmDialog);
		const row = await rowOf('Lab station');
		const action = row.getByRole('button', { name: `${t('power.change')}: Lab station` });
		await fireEvent.click(action);
		const confirm = within(await screen.findByRole('dialog'));
		await fireEvent.click(confirm.getByRole('button', { name: t('power.change') }));
		expect(mocks.put).toHaveBeenCalledWith(`${endpoint}/resident-one/power`, { mode: 'on_demand', confirm_shutdown: true }, expect.any(String), 'alpha');
		await row.findByText(t('power.current', { mode: t('power.onDemand') }));
		expect(onchanged).toHaveBeenCalledTimes(1);
	});

	it.each([
		['external', 'externalOnly'], ['linked', 'linkedOnly'], ['managed', 'rebootRestricted'],
	] as const)('disables the two-way action for a %s resident-only instance and gives the reason', async (management, key) => {
		rows = [lane({ management, capabilities: { power: false } })];
		open();
		const row = await rowOf('Lab station');
		const action = row.getByRole<HTMLButtonElement>('button', { name: `${t('power.change')}: Lab station` });
		expect(action.disabled).toBe(true);
		expect(row.getByText(t(`power.${key}`))).toBeTruthy();
		expect(row.getByText(t('power.current', { mode: t('power.resident') }))).toBeTruthy();
	});

	it('names how an instance got here, never as something to press', async () => {
		rows = [lane(), lane({ resident_id: 'two', name: 'Linked lab', management: 'linked' })];
		open();
		expect((await rowOf('Lab station')).getByText(to('origin.managed'))).toBeTruthy();
		expect((await rowOf('Linked lab')).getByText(to('origin.linked'))).toBeTruthy();
		expect(screen.queryByText(t('management.managed'))).toBeNull();
	});

	it('shows an instance that waits for a person as an error with the reason', async () => {
		rows = [
			lane({ status: 'starting', ready: false, phase: 'ssh', ssh: 'failed', last_error_code: 'gpu_resident_ssh_port_closed' }),
			lane({ resident_id: 'two', name: 'Private lab', floating_ip: '192.168.0.20', private_only: true, access_mode: 'private' }),
			lane({ resident_id: 'three', name: 'Broken lab', status: 'error', ready: false, phase: 'booting', ssh: 'unknown', last_error_code: 'gpu_resident_instance_missing', check: { checked_at: at(-HOUR), state: 'stopped' } }),
		];
		open();
		const row = await rowOf('Lab station');
		expect(row.getByText(tr('resident.status.error'))).toBeTruthy();
		expect(row.queryByText(tr('resident.status.starting'))).toBeNull();
		expect(row.getByText(tv('error.sshClosed'))).toBeTruthy();
		expect(row.getByText(to('ssh.failed'))).toBeTruthy();
		const inside = await rowOf('Private lab');
		expect(inside.getByText('192.168.0.20')).toBeTruthy();
		expect(inside.getByText(to('access.private'))).toBeTruthy();
		const broken = await rowOf('Broken lab');
		expect(broken.getByText(to('reason.missing'))).toBeTruthy();
		expect(broken.getByText(to('action.recreate'))).toBeTruthy();
		expect(document.body.textContent).not.toMatch(/gpu_resident_/);
	});

	it('does not present an old or missing check as healthy', async () => {
		rows = [
			lane({ ssh: 'unknown', check: { checked_at: at(-HOUR), state: 'stale' } }),
			lane({ resident_id: 'two', name: 'Unseen lab', ssh: 'unknown', check: { checked_at: null, state: 'unknown' } }),
		];
		open();
		const row = await rowOf('Lab station');
		expect(row.getByText(to('state.unconfirmed'))).toBeTruthy();
		expect(row.queryByText(tr('resident.status.ready'))).toBeNull();
		expect((await rowOf('Unseen lab')).getByText(to('check.never'))).toBeTruthy();
	});

	it('marks everything as unread once the server cannot be asked, and recovers', async () => {
		open();
		await rowOf('Lab station');
		failing = true;
		await fireEvent.click(screen.getByRole('button', { name: tc('autoRefresh.refreshNow') }));
		await waitFor(async () => expect((await rowOf('Lab station')).getByText(to('state.unread'))).toBeTruthy());
		const row = await rowOf('Lab station');
		expect(row.queryByText(to('ssh.ok'))).toBeNull();
		expect(row.getByText(to('ssh.unknown'))).toBeTruthy();
		failing = false;
		await fireEvent.click(screen.getByRole('button', { name: tc('autoRefresh.refreshNow') }));
		await waitFor(async () => expect((await rowOf('Lab station')).getByText(tr('resident.status.ready'))).toBeTruthy());
	});

	it('says so when the state was never read', async () => {
		failing = true;
		open();
		expect(await screen.findByText(to('list.readFailed'))).toBeTruthy();
		expect(screen.queryByRole('table')).toBeNull();
	});

	it('shows a CPU and memory change that did not work', async () => {
		rows = [lane({ resize: { step: 'done', result: 'failed', error_code: 'gpu_resident_resize_quota' } })];
		open();
		expect((await rowOf('Lab station')).getByText(new RegExp(to('work.resizeFailed')))).toBeTruthy();
	});

	it('opens the wizard from the create button', async () => {
		mocks.get.mockImplementation(async (path: string) => path.endsWith('/status') ? { observed_at: at(0), residents: [] } : path.endsWith('/permissions') ? { can_write: true } : []);
		open();
		await fireEvent.click(await screen.findByRole('button', { name: to('list.create') }));
		await waitFor(() => expect(document.querySelector('[data-tour="gpu-create-body"]')).toBeTruthy());
	});

	it('requires the exact instance name before calling remove, and keeps the boot disk', async () => {
		const onchanged = vi.fn();
		open({ onchanged });
		await fireEvent.click((await rowOf('Lab station')).getByRole('button', { name: `${tl('action.delete')} Lab station` }));
		const dialog = within(await screen.findByRole('dialog', { name: tl('delete.title', { name: 'Lab station' }) }));
		await dialog.findByText(tp('removal.kept', { disk: 'Lab station-boot-3f2a', size: '1,000', project: 'Research' }));
		const input = dialog.getByRole('textbox');
		const confirm = dialog.getByRole<HTMLButtonElement>('button', { name: tp('removal.submitKeep') });
		await fireEvent.input(input, { target: { value: 'Lab' } });
		expect(confirm.disabled).toBe(true);
		expect(mocks.post).not.toHaveBeenCalled();
		await fireEvent.input(input, { target: { value: 'Lab station' } });
		await fireEvent.click(confirm);
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith(`${endpoint}/resident-one/delete`, { delete_boot_disk: false, confirmation: 'Lab station' }, 'access', 'alpha');
		expect(mocks.delete).not.toHaveBeenCalled();
	});

	it('lets the choice about a boot disk that could not be deleted be changed', async () => {
		const removal = { delete_boot_disk: true, boot_volume_id: 'disk', requested_at: at(-HOUR) };
		rows = [lane({ status: 'removing', ready: false, removal, last_error_code: 'gpu_resident_disk_delete_failed' }),
			lane({ resident_id: 'resident-two', name: 'Leaving station', status: 'removing', ready: false, removal, last_error_code: 'gpu_resident_disk_delete_pending' })];
		open();
		const stuck = await rowOf('Lab station');
		expect(stuck.getByText(tp('error.diskDeleteFailed'))).toBeTruthy();
		expect(stuck.getByRole<HTMLButtonElement>('button', { name: `${tl('action.delete')} Lab station` }).disabled).toBe(false);
		const leaving = await rowOf('Leaving station');
		expect(leaving.getByText(tp('error.diskDeletePending'))).toBeTruthy();
		expect(leaving.queryByText(to('action.recreate'))).toBeNull();
		expect(leaving.getByRole<HTMLButtonElement>('button', { name: `${tl('action.delete')} Leaving station` }).disabled).toBe(true);
	});

	it.each([
		['managed', true], ['linked', false], ['external', false],
	] as const)('offers disconnecting for a %s one, and deleting only for a managed instance', async (management, deletes) => {
		rows = [lane({ management })];
		open();
		const row = await rowOf('Lab station');
		expect(row.getByRole('button', { name: `${tl('action.disconnect')} Lab station` })).toBeTruthy();
		expect(row.queryByRole('button', { name: `${tl('action.delete')} Lab station` }) !== null).toBe(deletes);
		await fireEvent.click(row.getByRole('button', { name: `${tl('action.disconnect')} Lab station` }));
		await screen.findByRole('dialog', { name: tl('disconnect.title', { name: 'Lab station' }) });
		expect(screen.queryByRole('dialog', { name: tl('delete.title', { name: 'Lab station' }) })).toBeNull();
	});

	it('follows a disconnection and shows its result after the row is gone', async () => {
		vi.useFakeTimers({ shouldAdvanceTime: true });
		try {
			rows = [lane({ status: 'disconnecting', ready: false, disconnect: { step: 'finish', requested_at: at(-HOUR), delete_homes: false, abandoned: false } })];
			open();
			const row = await rowOf('Lab station');
			expect(row.getByText(tl('status.disconnecting'))).toBeTruthy();
			expect(row.getByRole<HTMLButtonElement>('button', { name: `${tl('action.disconnect')} Lab station` }).disabled).toBe(true);
			expect(row.getByRole<HTMLButtonElement>('button', { name: `${tl('action.delete')} Lab station` }).disabled).toBe(true);
			rows = [];
			await vi.advanceTimersByTimeAsync(5500);
			expect(await screen.findByText(tl('result.done', { name: 'Lab station' }))).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: tc('actions.close') }));
			expect(screen.queryByText(tl('result.done', { name: 'Lab station' }))).toBeNull();
		} finally {
			vi.useRealTimers();
		}
	});

	it('forgets the rows of another person or project at once', async () => {
		open();
		await rowOf('Lab station');
		mocks.get.mockReturnValue(new Promise(() => {}));
		auth.update((value) => ({ ...value, projectId: 'beta' }));
		authReady.set(true);
		await waitFor(() => expect(screen.queryByRole('link', { name: 'Lab station' })).toBeNull());
	});
});
