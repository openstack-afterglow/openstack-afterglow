import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-external';
import { t as tr } from '$lib/i18n/ns/gpu-resident';
import { t as tn } from '$lib/i18n/ns/gpu-reservation';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import { auth, authReady } from '$lib/stores/auth';
import type { ServerSetup } from '$lib/types/gpuReservation';
import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
import ResidentCreatePanel from '../create/ResidentCreatePanel.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', async () => ({ api, ApiError: (await import('$lib/api/errors')).ApiError, getBaseUrl: () => 'http://localhost:8000' }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: vi.fn() }));
vi.hoisted(() => { vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} })); });

const setups = '/api/v1/gpu-reservations/server-setups';
const account = 'agm_1a2b3c4d5e';
const command = 'curl -fsSL https://cloud.example.org/api/v1/setup/abcdefghijklmnopqrstuvwx | sudo bash';
const fingerprint = `SHA256:${'A'.repeat(43)}`;
const other = `SHA256:${'B'.repeat(43)}`;
const initialAuth = get(auth);
const NAMES = ['setup', 'host_key', 'check', 'register', 'packages'] as const;
type Status = ServerSetup['stages'][number]['status'];

function answer(fields: Partial<ServerSetup> = {}, statuses: Status[] = [], errorCode: string | null = null): ServerSetup {
	const kind = fields.kind ?? 'external';
	return {
		id: 's1', kind, state: 'waiting', expires_at: Math.floor(Date.now() / 1000) + 1800, account, fetched: false, error_code: errorCode,
		stages: (kind === 'linked' ? NAMES.slice(0, 1) : NAMES).map((name, index) => ({
			name, status: statuses[index] ?? 'pending', error_code: ['failed', 'skipped'].includes(statuses[index]) ? errorCode : null,
		})),
		ports: [], host_keys: [], host_key_fingerprint: null, facts: null, packages: null, resident_id: null, ...fields,
	};
}
let current: ServerSetup | ApiError;
let accepted: ReturnType<typeof vi.fn<() => void>>;
let detail: ReturnType<typeof vi.fn<(id: string) => void>>;

beforeEach(() => {
	vi.resetAllMocks();
	vi.useFakeTimers({ shouldAdvanceTime: true });
	current = answer();
	accepted = vi.fn<() => void>();
	detail = vi.fn<(id: string) => void>();
	auth.set({ ...initialAuth, token: 'test', sessionId: 'session', projectId: 'alpha', availableProjects: [{ id: 'alpha', name: 'Research' }], userId: 'manager' });
	authReady.set(true);
	api.delete.mockResolvedValue({});
	api.get.mockImplementation(async (path: string) => {
		if (path.startsWith(setups)) {
			if (current instanceof ApiError) throw current;
			return current;
		}
		if (path.endsWith('/preflight')) return { limit_reached: false, limit: 32, default_always_attached: false, instance_ssh: null, security_groups: [] };
		if (path.endsWith('/permissions')) return { can_write: true };
		if (path.endsWith('/resident-instances/status')) return { observed_at: '', residents: [] };
		if (path.endsWith('/api/v1/instances')) {
			return [{ id: 'vm-1', name: 'trainer', status: 'ACTIVE', flavor_name: 'g1', flavor_id: 'f1', ip_addresses: [{ addr: '10.0.0.9', type: 'floating' }] }];
		}
		return [];
	});
	api.post.mockImplementation(async (path: string, body: { kind: 'external' | 'linked' }) =>
		path === setups ? { ...answer({ kind: body.kind }), command, download_command: `${command} -o` } : {});
});
afterEach(() => { cleanup(); vi.useRealTimers(); authReady.set(false); auth.set(initialAuth); });

const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const fill = (label: string, value: string) => fireEvent.input(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } });
const poll = () => vi.advanceTimersByTimeAsync(2600);

async function openStep(method = t('name'), setupAvailable = true): Promise<void> {
	render(ResidentCreatePanel, {
		projects: [{ id: 'alpha', name: 'Research' }], projectId: 'alpha', residents: [], managementAccount: account, managementPublicKey: 'ssh-ed25519 AAAA',
		externalEnabled: true, externalSetupCommand: `sudo useradd ${account}`, setupAvailable, onclose: vi.fn(), onaccepted: accepted, ondetail: detail,
	});
	await fireEvent.click(await screen.findByRole('radio', { name: new RegExp(method) }));
	await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
	await fireEvent.click(button(tw('footer.next')));
}

async function make(): Promise<void> {
	await openStep();
	await screen.findByText(t('setup.first'));
	await fill(tn('resident.name'), 'metal');
	await fill(t('address'), '10.20.0.5');
	expect(button(t('setup.create')).disabled).toBe(true);
	await fireEvent.click(screen.getByRole('checkbox', { name: t('root.accept') }));
	await fireEvent.click(button(t('setup.create')));
	await screen.findByText(command);
}

describe('one setup command for one server', () => {
	it('says why there is no short command without a public address and keeps the steps by hand open', async () => {
		await openStep(t('name'), false);
		await screen.findByText(t('setup.noAddress'));
		expect(screen.queryByRole('button', { name: t('setup.create') })).toBeNull();
		expect(screen.getByText(`sudo useradd ${account}`)).toBeTruthy();
		expect(screen.getByText(t('manual.show')).closest('details')?.open).toBe(true);
	});

	it('shows the command only after the server is described and root is agreed to', async () => {
		await make();
		expect(api.post).toHaveBeenCalledTimes(1);
		expect(api.post).toHaveBeenCalledWith(setups, {
			kind: 'external', name: 'metal', address: '10.20.0.5', ssh_port: 22, ssh_user: account, accept_root: true, reboot_allowed: false,
		}, 'test', 'alpha', expect.anything());
		expect(screen.getByText(t('setup.remaining', { minutes: 30 }))).toBeTruthy();
		expect(screen.getByText(t('setup.doesNot'))).toBeTruthy();
		expect(screen.getByText(t('setup.waiting'))).toBeTruthy();
		expect(screen.getByText(t('manual.show')).closest('details')?.open).toBe(false);
	});

	it('takes the command back when the address changes', async () => {
		await make();
		await fill(t('address'), '10.20.0.6');
		await waitFor(() => expect(screen.queryByText(command)).toBeNull());
		expect(api.delete).toHaveBeenCalledWith(`${setups}/s1`, 'test', 'alpha');
		expect(button(t('setup.create')).disabled).toBe(false);
	});

	it('follows the server without a click and ends with the added server', async () => {
		await make();
		current = answer({ fetched: true }, ['running']);
		await poll();
		// A download is no success.
		await screen.findByText(t('setup.fetched'));
		expect(screen.queryByText(t('setup.done'))).toBeNull();
		expect(accepted).not.toHaveBeenCalled();

		const keys = [{ key_type: 'ssh-ed25519', fingerprint }, { key_type: 'ssh-rsa', fingerprint: other }];
		current = answer({ state: 'checking', fetched: true, host_keys: keys }, ['done', 'running']);
		await poll();
		await screen.findByText(fingerprint);
		expect(screen.getByText(other)).toBeTruthy();
		expect(screen.queryByText(command)).toBeNull();
		expect(screen.getByLabelText(new RegExp(`^${t('address')}`)).closest('fieldset')?.disabled).toBe(true);

		const facts = { os: 'Ubuntu 24.04.1 LTS', gpus: [{ model: 'NVIDIA RTX A6000', count: 2 }], gpu_count: 2, problems: [], warnings: [] };
		const known = { fetched: true, host_keys: keys, host_key_fingerprint: fingerprint, facts, resident_id: 'r1' };
		current = answer({ ...known, state: 'checking' }, ['done', 'done', 'done', 'done', 'running']);
		await poll();
		await waitFor(() => expect(accepted).toHaveBeenCalledTimes(1));
		expect(screen.queryByText(other)).toBeNull();
		current = answer({ ...known, state: 'done', packages: { pending: 12, security: 3 } }, ['done', 'done', 'done', 'done', 'done']);
		await poll();
		await screen.findByText(t('setup.done'));
		expect(screen.getByText(t('setup.packages', { count: 12, security: 3 }))).toBeTruthy();
		expect(screen.getByText('Ubuntu 24.04.1 LTS · NVIDIA RTX A6000 ×2')).toBeTruthy();
		expect(accepted).toHaveBeenCalledTimes(1);
		const reads = api.get.mock.calls.filter(([path]) => path === `${setups}/s1`).length;
		await vi.advanceTimersByTimeAsync(10_000);
		expect(api.get.mock.calls.filter(([path]) => path === `${setups}/s1`)).toHaveLength(reads);
		await fireEvent.click(button(tr('detail.action')));
		expect(detail).toHaveBeenCalledWith('r1');
	});

	it('explains another host key and keeps the command for another run', async () => {
		await make();
		current = answer({ state: 'failed', fetched: true }, ['done', 'failed'], 'gpu_resident_host_key_mismatch');
		await poll();
		expect((await screen.findAllByText(t('setup.foreignKey'))).length).toBeGreaterThan(0);
		expect(screen.getByText(t('setup.retry'))).toBeTruthy();
		expect(screen.getByText(command)).toBeTruthy();
	});

	it('names the port that the server uses', async () => {
		await make();
		current = answer({ state: 'failed', fetched: true, ports: [2222] }, ['done', 'failed'], 'gpu_external_setup_port');
		await poll();
		await screen.findByText(t('setup.ports', { ports: '2222' }));
	});

	it('says when the command has expired or is gone', async () => {
		await make();
		current = answer({ state: 'expired', expires_at: 1 });
		await poll();
		await screen.findByText(t('setup.expired'));
		expect(screen.queryByText(command)).toBeNull();
		await fireEvent.click(button(t('setup.renew')));
		await screen.findByText(command);
		current = new ApiError(404, 'gpu_external_setup_not_found');
		await poll();
		await screen.findByText(t('error.setup_not_found'));
		expect(screen.queryByText(command)).toBeNull();
	});

	it('shows why no command was made', async () => {
		api.post.mockRejectedValue(new ApiError(429, 'gpu_external_setup_too_many'));
		await openStep();
		await fill(tn('resident.name'), 'metal');
		await fill(t('address'), '10.20.0.5');
		await fireEvent.click(screen.getByRole('checkbox', { name: t('root.accept') }));
		await fireEvent.click(button(t('setup.create')));
		await screen.findByText(t('error.setup_too_many'));
	});

	it('prepares an instance before it is linked, and leaves the proof to the link', async () => {
		await openStep(tr('management.linked'));
		await screen.findByText(t('linked.first'));
		await fireEvent.change(screen.getByRole('combobox', { name: new RegExp(tr('management.instance')) }), { target: { value: 'vm-1' } });
		await fireEvent.click(button(t('setup.create')));
		await screen.findByText(command);
		expect(api.post).toHaveBeenCalledWith(setups, { kind: 'linked', instance_id: 'vm-1', ssh_user: account }, 'test', 'alpha', expect.anything());
		current = answer({ kind: 'linked', state: 'done', fetched: true }, ['done']);
		await poll();
		await screen.findByText(t('linked.done'));
		expect(button(tw('footer.next')).disabled).toBe(false);
		expect(accepted).not.toHaveBeenCalled();
	});

	it('has a text of its own for every reason', () => {
		const texts = ['no_address', 'too_many', 'busy', 'not_found', 'unavailable', 'interrupted', 'failed', 'port', 'not_manager', 'packages_later', 'packages_failed']
			.map((code) => reservationErrorCodeText(`gpu_external_setup_${code}`));
		expect(new Set(texts).size).toBe(texts.length);
		expect(texts).not.toContain(t('error.other'));
	});
});
