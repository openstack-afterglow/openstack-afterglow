import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t as tcommon } from '$lib/i18n/ns/common';
import { t as tc } from '$lib/i18n/ns/gpu-create';
import { t } from '$lib/i18n/ns/gpu-external';
import { t as to } from '$lib/i18n/ns/gpu-operations';
import { t as tr } from '$lib/i18n/ns/gpu-resident';
import { t as tn } from '$lib/i18n/ns/gpu-reservation';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import { auth, authReady } from '$lib/stores/auth';
import { hostKeyName } from '$lib/stores/externalServer.svelte';
import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
import type { ExternalServerFacts, ExternalServerRemovalPreview, ResidentInstance } from '$lib/types/gpuReservation';
import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
import { compareDedicatedVram, gpuLabel, residentCan } from '$lib/utils/residentGpu';
import ResidentCreatePanel from '../create/ResidentCreatePanel.svelte';
import ExternalServerReboot from '../ExternalServerReboot.svelte';
import ExternalServerRemoval from '../ExternalServerRemoval.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', async () => ({ api, ApiError: (await import('$lib/api/errors')).ApiError, getBaseUrl: () => 'http://localhost:8000' }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: vi.fn() }));
vi.hoisted(() => { vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} })); });

const servers = '/api/v1/gpu-reservations/external-servers';
const account = 'agm_1a2b3c4d5e';
const fingerprint = `SHA256:${'A'.repeat(43)}`;
const initialAuth = get(auth);
const facts: ExternalServerFacts = {
	os: 'Ubuntu 24.04.1 LTS', gpus: [{ model: 'NVIDIA RTX A6000', count: 2 }], gpu_count: 2, problems: [], warnings: [],
};
let checked: ExternalServerFacts | ApiError;

beforeEach(() => {
	vi.resetAllMocks();
	checked = facts;
	auth.set({ ...initialAuth, token: 'test', sessionId: 'session', projectId: 'alpha', availableProjects: [{ id: 'alpha', name: 'Research' }], userId: 'manager' });
	authReady.set(true);
	api.get.mockImplementation(async (path: string) => {
		if (path.endsWith('/preflight')) return { limit_reached: false, limit: 32, default_always_attached: false, instance_ssh: null, security_groups: [] };
		if (path.endsWith('/permissions')) return { can_write: true };
		if (path.endsWith('/resident-instances/status')) return { observed_at: '', residents: [] };
		return [];
	});
	api.post.mockImplementation(async (path: string, body: Record<string, unknown>) => {
		if (path === `${servers}/host-key`) return { address: body.address, ssh_port: body.ssh_port, key_type: 'ssh-ed25519', fingerprint };
		if (path === `${servers}/check`) {
			if (checked instanceof ApiError) throw checked;
			return checked;
		}
		return {};
	});
});
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); });

const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const box = (name: string | RegExp) => screen.getByRole('checkbox', { name }) as HTMLInputElement;
const fill = (label: string, value: string) => fireEvent.input(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } });

async function openStep(externalEnabled = true): Promise<void> {
	render(ResidentCreatePanel, {
		projects: [{ id: 'alpha', name: 'Research' }], projectId: 'alpha', residents: [], managementAccount: account, managementPublicKey: 'ssh-ed25519 AAAA',
		externalEnabled, externalSetupCommand: `sudo useradd ${account}`, onclose: vi.fn(), onaccepted: vi.fn(), ondetail: vi.fn(),
	});
	if (!externalEnabled) return;
	await fireEvent.click(await screen.findByRole('radio', { name: new RegExp(t('name')) }));
	await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
	await fireEvent.click(button(tw('footer.next')));
	await screen.findByText(t('key.title'));
}

async function prove(): Promise<void> {
	await fill(tn('resident.name'), 'metal');
	await fill(t('address'), '10.20.0.5');
	await fireEvent.click(button(t('key.read')));
	await screen.findByText(fingerprint);
	await fireEvent.click(box(t('key.confirm')));
	await fireEvent.click(button(t('check.run')));
}

describe('external server wizard', () => {
	it('stays closed and says why when no network is allowed', async () => {
		await openStep(false);
		const choice = await screen.findByRole('radio', { name: new RegExp(t('name')) }) as HTMLInputElement;
		expect(choice.disabled).toBe(true);
		expect(screen.getByText(t('disabled'))).toBeTruthy();
	});

	it('adds a server only after the key is confirmed, the login works and root is agreed to', async () => {
		await openStep();
		expect(screen.getByText(t('root.body'))).toBeTruthy();
		expect(screen.getByText(`sudo useradd ${account}`)).toBeTruthy();
		expect(button(t('key.read')).disabled).toBe(true);
		await prove();
		await screen.findByText(t('check.ok'));
		expect(api.post).toHaveBeenCalledWith(`${servers}/check`, { address: '10.20.0.5', ssh_port: 22, ssh_user: account, host_key_fingerprint: fingerprint }, 'test', 'alpha', expect.anything());
		expect(button(tw('footer.next')).disabled).toBe(true);
		await fireEvent.click(box(t('root.accept')));
		await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
		await fireEvent.click(button(tw('footer.next')));
		await screen.findByText(t('review.help'));
		expect(screen.getByText('NVIDIA RTX A6000 ×2')).toBeTruthy();
		// Restarts are forbidden unless the manager chose otherwise, and the review says so.
		expect(screen.getByText(t('reboot.off'))).toBeTruthy();
		expect(screen.getByText(t('reboot.offHelp'))).toBeTruthy();
		await fireEvent.click(button(t('submit')));
		await waitFor(() => expect(api.post).toHaveBeenCalledWith(servers, {
			name: 'metal', address: '10.20.0.5', ssh_port: 22, ssh_user: account, host_key_fingerprint: fingerprint, accept_root: true, reboot_allowed: false, resident_id: expect.any(String),
		}, 'test', 'alpha', expect.anything()));
	});

	it('shows arm64, the CPU and one shared memory pool, not a zero or second VRAM capacity', async () => {
		checked = { ...facts, architecture: 'arm64', cpu_model: 'NVIDIA Grace (GB10)', memory_kind: 'unified',
			system_memory_bytes: 120 * 1024 ** 3, dedicated_vram_bytes: null, gpu_count: 1,
			gpus: [{ model: 'NVIDIA GB10', count: 1 }] };
		await openStep();
		await prove();
		await screen.findByText(t('hardware.armWarning'));
		expect(screen.getByText('arm64')).toBeTruthy();
		expect(screen.getByText('NVIDIA Grace (GB10)')).toBeTruthy();
		expect(screen.getAllByText(`${t('hardware.unified')}: 120 GiB`)).toHaveLength(1);
		expect(screen.queryByText(new RegExp(`^${t('hardware.vram')}:`))).toBeNull();
		expect(screen.queryByText(new RegExp(`^${t('hardware.ram')}:`))).toBeNull();
	});

	it('shows the type of the key that has to be compared, and long or repeated data only on demand', async () => {
		await openStep();
		const headings = screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent?.replace(/\s+/g, ' ').trim());
		expect(headings).toEqual([t('connect.title'), t('consent.title'), t('setup.title'), t('manual.title')].map((title, index) => `${index + 1} ${title}`));
		for (const text of [`sudo useradd ${account}`, 'ssh-ed25519 AAAA']) {
			const details = screen.getByText(text).closest('details')!;
			expect(details.open).toBe(false);
		}
		expect(button(`${t('copy')}: ${t('setup.full')}`).closest('details')).toBeNull();
		await prove();
		expect(screen.getByText(t('key.found', { type: 'ED25519' }))).toBeTruthy();
		expect(screen.getByText(t('key.types', { type: 'ED25519' }))).toBeTruthy();
		expect(['ssh-rsa', 'ecdsa-sha2-nistp256', 'ssh-ed448'].map(hostKeyName)).toEqual(['RSA', 'ECDSA', 'ssh-ed448']);
	});

	it('reports the added server as such, and offers what helps once it is finished', async () => {
		await openStep();
		await prove();
		await screen.findByText(t('check.ok'));
		await fireEvent.click(box(t('root.accept')));
		await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
		await fireEvent.click(button(tw('footer.next')));
		await screen.findByText(t('review.help'));
		await fireEvent.click(button(t('submit')));
		await screen.findByRole('heading', { name: to('dock.title.external') });
		expect(screen.getByText(to('progress.background.external'))).toBeTruthy();
		expect(screen.queryByText(to('dock.title.link'))).toBeNull();
		expect(screen.getAllByRole('list', { name: to('dock.steps') })).toHaveLength(1);

		const id = api.post.mock.calls.find(([path]) => path === servers)![1].resident_id;
		api.get.mockImplementation(async (path: string) => path.endsWith('/resident-instances/status')
			? { observed_at: '', residents: [{ resident_id: id, name: 'metal', management: 'external', status: 'ready', phase: 'ready', instance_id: null, check: { state: 'current' } }] } : []);
		const unmount = gpuOperations.mount();
		await screen.findByText(to('dock.external.ready'));
		expect(screen.queryByText(to('progress.background.external'))).toBeNull();
		expect(screen.queryByRole('button', { name: to('progress.close') })).toBeNull();
		for (const name of [tcommon('actions.close'), tr('detail.action'), to('progress.anotherExternal')]) expect(button(name)).toBeTruthy();
		unmount();
	});

	it('allows restarts only after the switch is turned off and the name is typed', async () => {
		await openStep();
		await prove();
		await screen.findByText(t('check.ok'));
		await fireEvent.click(box(t('root.accept')));
		const keep = screen.getByRole('switch', { name: t('reboot.off') }) as HTMLInputElement;
		expect(keep.checked).toBe(true);
		await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
		await fireEvent.click(keep);
		expect(screen.getByText(t('reboot.onHelp'))).toBeTruthy();
		expect(button(tw('footer.next')).disabled).toBe(true);
		await fill(tcommon('confirmText.label'), 'meta');
		expect(button(tw('footer.next')).disabled).toBe(true);
		await fill(tcommon('confirmText.label'), 'metal');
		await waitFor(() => expect(button(tw('footer.next')).disabled).toBe(false));
		// Another name of the server withdraws the confirmation.
		await fill(tn('resident.name'), 'metal-2');
		expect(button(tw('footer.next')).disabled).toBe(true);
		await fill(tcommon('confirmText.label'), 'metal-2');
		await fireEvent.click(button(tw('footer.next')));
		await screen.findByText(t('reboot.stateOn'));
		await fireEvent.click(button(t('submit')));
		await waitFor(() => expect(api.post).toHaveBeenCalledWith(servers, expect.objectContaining({ name: 'metal-2', reboot_allowed: true, reboot_confirmation: 'metal-2' }), 'test', 'alpha', expect.anything()));
	});

	it('forgets the confirmation and the check when the address changes', async () => {
		await openStep();
		await prove();
		await screen.findByText(t('check.ok'));
		await fill(t('address'), '10.20.0.6');
		expect(screen.queryByText(fingerprint)).toBeNull();
		expect(screen.queryByText(t('check.ok'))).toBeNull();
		expect(button(t('check.run')).disabled).toBe(true);
	});

	it('explains a server that cannot be managed and does not go on', async () => {
		checked = { ...facts, problems: ['sshd_allow_list'] };
		await openStep();
		await prove();
		await screen.findByText(t('error.sshd_allow_list'));
		await fireEvent.click(box(t('root.accept')));
		expect(button(tw('footer.next')).disabled).toBe(true);
		checked = new ApiError(422, 'gpu_external_address_openstack');
		await fireEvent.click(button(t('check.run')));
		await screen.findByText(t('error.address_openstack'));
	});
});

describe('external server removal', () => {
	const resident: ResidentInstance = { resident_id: 'metal', name: 'metal', management: 'external', gpu_profile: '', gpu_count: 0, status: 'ready', ready: true };
	const booking = { id: 'b1', user: 'alice', status: 'active', starts_at: '2026-12-26T00:00:00Z', ends_at: '2026-12-26T02:00:00Z', access_open: true };
	const seen: ExternalServerRemovalPreview = { reachable: true, error_code: null, management_account: account, cleanup_command: 'sudo userdel', accounts: ['alice'], bookings: [] };

	async function open(preview: ExternalServerRemovalPreview) {
		api.get.mockResolvedValue(preview);
		render(ExternalServerRemoval, { resident, onchanged: vi.fn() });
		const dialog = within(await screen.findByRole('dialog', { name: t('removal.title', { name: 'metal' }) }));
		await dialog.findByText(t('removal.remains'));
		await fireEvent.input(dialog.getByRole('textbox'), { target: { value: 'metal' } });
		return dialog;
	}

	it('withdraws the access of a server that answers', async () => {
		const dialog = await open(seen);
		expect(dialog.getByText(t('removal.accounts', { accounts: 'alice' }))).toBeTruthy();
		await fireEvent.click(dialog.getByRole('button', { name: t('removal.action') }));
		await waitFor(() => expect(api.delete).toHaveBeenCalledExactlyOnceWith('/api/v1/gpu-reservations/resident-instances/metal', 'test', 'alpha'));
		expect(api.post).not.toHaveBeenCalled();
	});

	it('waits for open bookings of a server that answers', async () => {
		const dialog = await open({ ...seen, bookings: [booking] });
		expect(dialog.getByText(t('removal.openFirst', { count: 1 }))).toBeTruthy();
		expect((dialog.getByRole('button', { name: t('removal.action') }) as HTMLButtonElement).disabled).toBe(true);
	});

	it('drops a server that is gone only after an explicit confirmation of what stays open', async () => {
		const dialog = await open({ ...seen, reachable: false, error_code: 'gpu_external_unreachable', bookings: [booking] });
		expect(dialog.getByText(t('removal.open', { accounts: 'alice' }))).toBeTruthy();
		const submit = dialog.getByRole('button', { name: t('removal.action') }) as HTMLButtonElement;
		expect(submit.disabled).toBe(true);
		await fireEvent.click(dialog.getByRole('checkbox', { name: t('removal.force') }));
		await fireEvent.click(submit);
		await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith(`${servers}/metal/abandon`, { confirmation: 'metal', booking_ids: ['b1'] }, 'test', 'alpha'));
		expect(api.delete).not.toHaveBeenCalled();
	});
});

describe('restart setting of a registered server', () => {
	const setting = `${servers}/metal/reboot-setting`;
	function open(allowed: boolean) {
		const onchanged = vi.fn();
		render(ExternalServerReboot, { residentId: 'metal', name: 'metal', allowed, token: 'test', projectId: 'alpha', onchanged });
		return onchanged;
	}

	it('needs the typed name to allow restarts', async () => {
		api.put.mockResolvedValue({});
		const onchanged = open(false);
		expect(screen.getByText(t('reboot.off'))).toBeTruthy();
		await fireEvent.click(button(t('reboot.allow')));
		const dialog = within(await screen.findByRole('dialog', { name: t('reboot.allowTitle', { name: 'metal' }) }));
		const submit = dialog.getByRole('button', { name: t('reboot.allow') }) as HTMLButtonElement;
		expect(submit.disabled).toBe(true);
		await fireEvent.input(dialog.getByRole('textbox'), { target: { value: 'Metal' } });
		expect(submit.disabled).toBe(true);
		await fireEvent.input(dialog.getByRole('textbox'), { target: { value: 'metal' } });
		await fireEvent.click(submit);
		await waitFor(() => expect(api.put).toHaveBeenCalledExactlyOnceWith(setting, { allowed: true, confirmation: 'metal' }, 'test', 'alpha'));
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
	});

	it('confirms or cancels forbidding without needing the server name', async () => {
		api.put.mockResolvedValue({});
		const onchanged = open(true);
		expect(screen.getByText(t('reboot.stateOn'))).toBeTruthy();
		const trigger = button(t('reboot.off'));
		await fireEvent.click(trigger);
		let dialog = within(await screen.findByRole('dialog', { name: t('reboot.forbidTitle', { name: 'metal' }) }));
		expect(api.put).not.toHaveBeenCalled();
		expect(dialog.getByText(t('reboot.policyOnly'))).toBeTruthy();
		await fireEvent.click(dialog.getByRole('button', { name: tcommon('actions.cancel') }));
		expect(api.put).not.toHaveBeenCalled();
		await fireEvent.click(trigger);
		dialog = within(await screen.findByRole('dialog'));
		await fireEvent.click(dialog.getByRole('button', { name: t('reboot.off') }));
		await waitFor(() => expect(api.put).toHaveBeenCalledExactlyOnceWith(setting, { allowed: false }, 'test', 'alpha'));
		await waitFor(() => expect(onchanged).toHaveBeenCalledWith(false));
	});

	it('says that nothing changed when the request is refused', async () => {
		api.put.mockRejectedValue(new ApiError(409, 'gpu_external_reboot_confirmation'));
		const onchanged = open(true);
		await fireEvent.click(button(t('reboot.off')));
		const dialog = within(await screen.findByRole('dialog'));
		await fireEvent.click(dialog.getByRole('button', { name: t('reboot.off') }));
		await screen.findByText(t('error.reboot_confirmation'));
		expect(onchanged).not.toHaveBeenCalled();
	});
});

it('names the hardware without inventing a profile, and follows the capabilities of the server', () => {
	expect(gpuLabel({ gpu_profile: '', gpu_count: 0 })).toBe(t('noGpu'));
	expect(gpuLabel({ gpu_profile: '', gpu_count: 3, gpus: [{ model: 'A', count: 2 }, { model: 'B', count: 1 }] })).toBe('A ×2, B ×1');
	expect(gpuLabel({ gpu_profile: 'H100', gpu_count: 2 })).toBe('H100 ×2');
	expect(residentCan({ management: 'external', capabilities: { volumes: false } }, 'volumes')).toBe(false);
	expect(residentCan({ management: 'linked' }, 'resize')).toBe(false);
	expect(residentCan({ management: 'managed' }, 'resize')).toBe(true);
});

it('never shows a server code', () => {
	for (const code of ['gpu_external_disabled', 'gpu_external_new_reason', 'gpu_external_removal_changed', 'gpu_resident_external_unsupported', 'gpu_resident_account_refused']) {
		expect(reservationErrorCodeText(code)).toBeTruthy();
		expect(reservationErrorCodeText(code)).not.toContain('gpu_');
	}
	expect(tr('management.linked')).toBeTruthy();
	expect(tc('title')).toBeTruthy();
});

it('sorts known dedicated VRAM first, ignoring unified and unknown capacity', () => {
	const known = { memory_kind: 'dedicated', dedicated_vram_bytes: 24 * 1024 ** 3 } as const;
	const unified = { memory_kind: 'unified', system_memory_bytes: 120 * 1024 ** 3 } as const;
	const larger = { ...known, dedicated_vram_bytes: 48 * 1024 ** 3 };
	expect([unified, known, {}, larger].sort(compareDedicatedVram)).toEqual([larger, known, unified, {}]);
});
