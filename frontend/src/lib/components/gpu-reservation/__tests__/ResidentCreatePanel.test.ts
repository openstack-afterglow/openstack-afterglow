import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
import { t as tc } from '$lib/i18n/ns/common';
import { t as tp } from '$lib/i18n/ns/gpu-create';
import { t as td } from '$lib/i18n/ns/gpu-protection';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
import type { FlavorComposition, FlavorComposerSnapshot, FlavorOption } from '$lib/types/flavor';
import type { ResidentInstance, ResidentPreflight, SshReach } from '$lib/types/gpuReservation';
import ResidentCreatePanel from '../create/ResidentCreatePanel.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError: class ApiError extends Error {}, getBaseUrl: () => 'http://localhost:8000' }));
const hooks = vi.hoisted(() => ({ leave: undefined as ((navigation: unknown) => void) | undefined }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: (run: (navigation: unknown) => void) => { hooks.leave = run; } }));
vi.hoisted(() => {
	vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
});

const endpoint = '/api/v1/gpu-reservations/resident-instances';
const base: FlavorComposition = { vcpus: 2, ram_mb: 1024, gpu_profile_id: null, gpu_count: 0 };
const gpu = { ...base, gpu_profile_id: 'h100', gpu_count: 1 };
const initialAuth = get(auth);
const projects = [{ id: 'alpha', name: 'Research' }, { id: 'beta', name: 'Rendering' }];
const managementAccount = 'agm_1a2b3c4d5e';
const managementPublicKey = 'ssh-ed25519 AAAA-test resident-management';

function flavor(id: string, spec: FlavorComposition = gpu): FlavorOption {
	return {
		id, name: id, vcpus: spec.vcpus, ram: spec.ram_mb, disk: 0, is_public: false,
		composition: spec, gpu_primary_aliases: spec.gpu_profile_id ? [{
			name: 'h100', profile_name: 'H100', resource_class: 'CUSTOM_H100', count: spec.gpu_count,
		}] : [],
		eligibility: {
			selectable: true,
			requirements: { instances: 1, cores: spec.vcpus, ram_mb: spec.ram_mb, gpus: {} },
			remaining: { instances: 5, cores: 16, ram_mb: 32768, gpus: {} }, blockers: [],
			capacity: { status: 'available', checked_at: '2026-12-01T00:00:00Z', candidate_hosts: 1, cpu_resource_class: 'VCPU', remaining_vcpus: 16, remaining_ram_mb: 32768 },
		},
	};
}

function composerOptions(): FlavorComposerSnapshot {
	const regions = [{ vcpus: { min: 2, max: 16, step: 2 }, ram_mb: { min: 1024, max: 32768, step: 1024 } }];
	return {
		checked_at: '2026-12-01T00:00:00Z', status: 'available', gpu_profiles: [{ id: 'h100', name: 'H100' }],
		variants: [base, gpu, { ...gpu, gpu_count: 2 }].map(spec => ({
			gpu_profile_id: spec.gpu_profile_id, gpu_count: spec.gpu_count, status: 'available', regions,
			preview: flavor('composer-preview', spec),
		})),
	};
}

const group = (name: string, ssh: SshReach) => ({ id: `sg-${name}`, name, ssh });
let preflight: ResidentPreflight | null;
let privateOnly: { checked: boolean; refusal: string | null };
let capacity: unknown;
let quotas: Record<string, unknown>;
let composerProfiles: boolean;
let highPerformance: (vcpus: number) => boolean;
let saved: FlavorOption[];
let betaWrite: boolean;
let protectionReadable: boolean;
let planFits: boolean;
function options(path: string, _token: string, project: string) {
	if (path.includes('/preflight/private-only')) return privateOnly;
	if (path.includes('/preflight')) {
		if (!preflight) throw new Error('offline');
		return { ...preflight, instance_ssh: path.includes('instance_id=') ? preflight.instance_ssh : null };
	}
	if (path.endsWith('/resident-protection')) {
		if (!protectionReadable) throw new Error('offline');
		return { defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' }, residents: [] };
	}
	if (path.includes('/gpu-reservations/high-performance?')) {
		return { qualifies: highPerformance(Number(new URLSearchParams(path.split('?')[1]).get('vcpus'))) };
	}
	if (path.endsWith('/capacity')) {
		if (!capacity) throw new Error('offline');
		return capacity;
	}
	if (path.endsWith('/resident-instances/status')) return { observed_at: '', residents: [] };
	if (path.endsWith('composer-options')) return composerProfiles ? composerOptions() : { ...composerOptions(), gpu_profiles: [], variants: [] };
	if (path.endsWith('/compositions')) return { items: saved };
	if (path.includes('/flavors?capacity=create')) return [...(composerProfiles ? [flavor(`gpu-${project}`, { ...gpu, vcpus: 8, ram_mb: 16384 })] : []), flavor(`cpu-${project}`, base)];
	if (path.endsWith('/images')) return [{ id: `image-${project}`, name: `${project}-linux:v1`, repository: `${project}-linux`, tag: 'v1', status: 'active', min_disk: 32 }];
	if (path.endsWith('/networks')) return [
		{ id: `net-${project}`, name: `${project} network` },
		{ id: 'provider', name: 'Provider', is_external: true, is_shared: false },
	];
	if (path === '/api/v1/instances') {
		const server = {
			status: 'ACTIVE', flavor_name: 'GPU H100',
			ip_addresses: [{ addr: '10.0.0.5', type: 'fixed' }, { addr: '203.0.113.10', type: 'floating' }],
		};
		return [
			{ ...server, id: `server-${project}`, name: `${project} GPU` },
			{ ...server, id: 'server-one', name: 'Already linked' },
			{ ...server, id: 'server-off', name: 'Stopped GPU', status: 'SHUTOFF' },
			{ ...server, id: 'server-busy', name: 'Busy GPU', task_state: 'rebooting' },
			{ ...server, id: 'server-unaddressed', name: 'GPU without address', ip_addresses: [] },
			{ ...server, id: 'server-private', name: 'Private GPU', ip_addresses: [{ addr: '10.0.0.5', type: 'fixed', network_name: 'private' }] },
			{ ...server, id: 'server-provider', name: 'Provider GPU', ip_addresses: [{ addr: '203.0.113.11', type: 'fixed', network_name: 'Provider' }] },
		];
	}
	if (path.endsWith('/permissions')) return { can_write: project !== 'beta' || betaWrite };
	if (path.endsWith('/quotas')) return quotas;
	throw new Error(`Unexpected path ${path}`);
}

beforeEach(() => {
	saved = [];
	betaWrite = true;
	protectionReadable = true;
	planFits = true;
	hooks.leave = undefined;
	composerProfiles = true;
	highPerformance = () => false;
	preflight = { limit_reached: false, limit: 32, default_always_attached: false, instance_ssh: 'open', security_groups: [group('default', 'closed'), group('ssh', 'open'), group('office', 'limited')] };
	privateOnly = { checked: true, refusal: null };
	capacity = { policy_ready: true, profiles: [{ domain_limit: 4, project_limit: 4, domain_available: 3, project_available: 3 }] };
	quotas = { native_compute: { instances: { limit: 10, in_use: 1 }, cores: { limit: 64, in_use: 2 }, ram: { limit: 262144, in_use: 1024 } }, storage: { gigabytes: { limit: 500, in_use: 50 } } };
	mocks.get.mockReset().mockImplementation(async (...args: [string, string, string]) => options(...args));
	mocks.post.mockReset().mockImplementation(async (path, body, _token, _project, opts) => {
		if (path === endpoint) return {};
		if (path.endsWith('/resident-protection/plan')) return { projects: [{ project_id: 'alpha', fits: planFits, rows: [] }], refused: [], fits: planFits };
		opts.beforeDispatch();
		const result = flavor('managed-native', body);
		saved = [result];
		return result;
	});
	mocks.delete.mockReset().mockResolvedValue({});
	auth.set({ ...initialAuth, token: 'access', sessionId: 'resident-test', projectId: 'alpha', availableProjects: projects, userId: 'manager', identityDomainId: 'home', domainId: 'domain', roles: ['member'] });
	authReady.set(true);
	logoutInProgress.set(false);
	projectSwitching.set(false);
});
afterEach(() => {
	for (const entry of gpuOperations.list) gpuOperations.dismiss(entry.id);
	cleanup();
	 authReady.set(false); auth.set(initialAuth); });

const resident: ResidentInstance = {
	resident_id: 'resident-one', name: 'Lab station', project_id: 'alpha', instance_id: 'server-one',
	gpu_profile: 'H100', gpu_count: 2, status: 'error', ready: false, flavor_id: 'gpu-alpha',
	image_id: 'image-alpha', network_id: 'net-alpha', boot_volume_size_gb: 128,
	floating_ip: '203.0.113.4', last_error_code: 'gpu_resident_instance_missing',
};
const inside = (selector: string) => document.querySelector<HTMLButtonElement>(`button${selector}, ${selector} button`)!;
const nextButton = () => inside('[data-tour="wizard-next"]');
const cancelButton = () => inside('[data-tour="wizard-cancel"]');
const panel = () => document.querySelector<HTMLElement>('[data-tour="gpu-create-panel"]')!;
const hint = () => [...panel().querySelectorAll('p[role="status"]')].at(-1)?.textContent?.trim();
const stepName = () => document.querySelector<HTMLElement>('[data-tour="gpu-create-body"]')?.dataset.step;
async function next(to: string) {
	await waitFor(() => expect(nextButton().disabled).toBe(false));
	await fireEvent.click(nextButton());
	await waitFor(() => expect(stepName()).toBe(to));
}
/** Creates without a schedule for the boot disk. */
async function unprotected() {
	await fireEvent.click(await screen.findByRole('checkbox', { name: td('create.enable') }));
}
async function back(to: string) {
	await fireEvent.click(inside('[data-tour="wizard-prev"]'));
	await waitFor(() => expect(stepName()).toBe(to));
}
async function selectProject(id: string) { await fireEvent.change(await screen.findByRole('combobox', { name: t('column.project') }), { target: { value: id } }); }
async function selectGpu() {
	const trigger = await screen.findByRole('button', { name: tw('composer.gpuType') });
	await waitFor(() => expect(trigger.hasAttribute('disabled')).toBe(false));
	await fireEvent.click(trigger);
	await fireEvent.click(await screen.findByRole('option', { name: 'H100 h100' }));
}
async function selectImage(project: string) {
	await fireEvent.click(await screen.findByRole('button', { name: tw('image.repositoryLabel', { name: `${project}-linux` }) }));
	await fireEvent.click(screen.getByRole('button', { name: tw('image.selectLabel', { name: `${project}-linux:v1` }) }));
}

const callbacks = { onclose: vi.fn(), onaccepted: vi.fn(), ondetail: vi.fn() };
function open(props: Record<string, unknown> = {}) {
	for (const callback of Object.values(callbacks)) callback.mockReset();
	return render(ResidentCreatePanel, { projects, projectId: 'alpha', residents: [], managementAccount, managementPublicKey, ...callbacks, ...props });
}
async function stay() {
	const question = screen.getByText(tp('leave.confirm')).closest<HTMLElement>('[role="dialog"], [role="alertdialog"]')!;
	await fireEvent.click(within(question).getByRole('button', { name: tc('actions.cancel') }));
}
/** Up to the network step with a GPU size of the given project. */
async function toNetwork(project = 'alpha') {
	await next('image');
	await selectImage(project);
	await waitFor(() => expect(stepName()).toBe('flavor'));
	await selectGpu();
	await next('network');
}
async function toReview(project = 'alpha', name = 'Render station') {
	await toNetwork(project);
	await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
	await next('disk');
	await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: name } });
	await unprotected();
	await next('review');
}

describe('resident instance wizard', () => {
	it('creates an instance step by step and shows the real progress', async () => {
		open();
		await selectProject('beta');
		await next('image');
		expect(hint()).toBe(tp('missing.image'));
		expect(nextButton().disabled).toBe(true);
		await selectImage('beta');
		await waitFor(() => expect(stepName()).toBe('flavor'));
		expect(nextButton().disabled).toBe(true);
		await selectGpu();
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.cores') }), { target: { value: '6' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.ram') }), { target: { value: '8' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.gpuCount') }), { target: { value: '2' } });
		await next('network');
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-beta' } });
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Render station' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '96' } });
		await unprotected();
		await next('review');
		const review = document.querySelector('[data-tour="gpu-create-body"]')!.textContent;
		for (const text of ['Rendering', 'beta-linux:v1', 'beta network', 'Render station', '96 GB', 'ssh']) expect(review).toContain(text);
		expect(mocks.post.mock.calls.filter(([path]) => path === endpoint)).toHaveLength(0);
		await fireEvent.click(nextButton());

		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		const [published, registered] = mocks.post.mock.calls;
		expect(published).toEqual([expect.stringMatching(/^\/api\/v1\/flavors\/compositions\?operation_id=/), { vcpus: 6, ram_mb: 8192, gpu_profile_id: 'h100', gpu_count: 2 }, 'access', 'beta', expect.any(Object)]);
		const residentId = registered[1].resident_id;
		expect(residentId).toMatch(/^[0-9a-f-]{36}$/);
		expect(registered).toEqual([endpoint, {
			resident_id: residentId, management: 'managed', name: 'Render station', flavor_id: 'managed-native', image_id: 'image-beta', network_id: 'net-beta',
			boot_volume_size_gb: 96, availability_zone: null, security_groups: ['ssh'],
		}, 'access', 'beta', expect.objectContaining({ idempotencyKey: residentId })]);
		expect(document.querySelector('[data-tour="gpu-create-progress"]')).toBeTruthy();
		expect(document.querySelector('[data-tour="wizard-nav"]')).toBeNull();
		// Closing afterwards asks nothing: the creation goes on and the card keeps showing it.
		await fireEvent.click(document.querySelector<HTMLButtonElement>('[data-tour="gpu-create-close"] button')!);
		expect(callbacks.onclose).toHaveBeenCalledOnce();
		expect(gpuOperations.find(residentId)).toMatchObject({ kind: 'create', name: 'Render station' });
	});

	it('keeps entries when going back and drops project choices when the project changes', async () => {
		open();
		await toNetwork();
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-alpha' } });
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Kept' } });
		await back('network');
		expect(screen.getByRole<HTMLSelectElement>('combobox', { name: tw('config.network.label') }).value).toBe('net-alpha');
		expect(screen.getByRole<HTMLInputElement>('checkbox', { name: /^ssh/ }).checked).toBe(true);
		await next('disk');
		expect(screen.getByRole<HTMLInputElement>('textbox', { name: tr('resident.name') }).value).toBe('Kept');
		for (const target of ['network', 'flavor', 'image', 'method']) await back(target);
		await selectProject('beta');
		await next('image');
		expect(screen.queryByRole('button', { name: tw('image.repositoryLabel', { name: 'alpha-linux' }) })).toBeNull();
		expect(nextButton().disabled).toBe(true);
	});

	it('links an instance with its management account and sends no creation fields', async () => {
		open({ residents: [{ ...resident, management: 'linked' }] });
		await fireEvent.click(screen.getByRole('radio', { name: new RegExp(t('management.linked')) }));
		await selectProject('beta');
		await next('instance');
		expect(screen.getByText(managementAccount, { exact: true })).toBeTruthy();
		expect(screen.getByText(managementPublicKey, { exact: true })).toBeTruthy();
		expect(screen.getByText(t('management.linkedHelp', { account: managementAccount }))).toBeTruthy();
		const picker = within(screen.getByRole('combobox', { name: t('management.instance') }));
		expect(picker.getByRole('option', { name: 'beta GPU · GPU H100 · 203.0.113.10' })).toBeTruthy();
		expect(picker.getByRole('option', { name: 'Provider GPU · GPU H100 · 203.0.113.11' })).toBeTruthy();
		expect(picker.queryByRole('option', { name: /alpha GPU|Already linked|Stopped GPU|Busy GPU|GPU without address|Private GPU/ })).toBeNull();
		expect(hint()).toBe(tp('missing.instance'));
		await fireEvent.change(screen.getByRole('combobox', { name: t('management.instance') }), { target: { value: 'server-beta' } });
		const account = screen.getByRole<HTMLInputElement>('textbox', { name: t('management.sshUser') });
		expect(account.value).toBe(managementAccount);
		await fireEvent.input(account, { target: { value: 'INVALID' } });
		expect(nextButton().disabled).toBe(true);
		expect(hint()).toBe(tp('missing.sshUser'));
		await fireEvent.input(account, { target: { value: 'gpu-admin' } });
		await next('review');
		await fireEvent.click(nextButton());
		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		const residentId = mocks.post.mock.calls[0]?.[1].resident_id;
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith(endpoint, {
			resident_id: residentId, management: 'linked', instance_id: 'server-beta', ssh_user: 'gpu-admin',
		}, 'access', 'beta', expect.objectContaining({ idempotencyKey: residentId }));
	});

	it('stops at an instance whose security groups keep management SSH out', async () => {
		preflight!.instance_ssh = 'closed';
		open({ vpnAvailable: true });
		await fireEvent.click(screen.getByRole('radio', { name: new RegExp(t('management.linked')) }));
		await next('instance');
		expect(screen.getByRole('option', { name: `Private GPU · GPU H100 · ${tv('create.privateAddress', { address: '10.0.0.5' })}` })).toBeTruthy();
		await fireEvent.change(screen.getByRole('combobox', { name: t('management.instance') }), { target: { value: 'server-alpha' } });
		expect(await screen.findByText(tp('block.instanceSshClosed'))).toBeTruthy();
		expect(nextButton().disabled).toBe(true);
		preflight!.instance_ssh = 'open';
		await fireEvent.click(screen.getByRole('button', { name: tp('check.again') }));
		await waitFor(() => expect(nextButton().disabled).toBe(false));
	});

	it.each([
		['the project is read-only', () => { betaWrite = false; }, 'block.readOnly'],
		['the domain has no GPU allocation and no other size', () => { composerProfiles = false; capacity = { policy_ready: true, profiles: [{ domain_limit: 0, project_limit: 0, domain_available: 0, project_available: 0 }] }; }, 'block.noGpu'],
		['every GPU is in use and there is no other size', () => { composerProfiles = false; capacity = { policy_ready: true, profiles: [{ domain_limit: 1, project_limit: 1, domain_available: 0, project_available: 0 }] }; }, 'block.gpuInUse'],
		['the instance quota is used up', () => { quotas = { ...quotas, native_compute: { instances: { limit: 2, in_use: 2 } } }; }, 'block.instanceQuota'],
		['no GPU flavor can be chosen', () => { composerProfiles = false; }, 'block.noFlavor'],
	] as const)('says before anything is chosen that %s', async (_name, change, message) => {
		change();
		open({ projectId: 'beta' });
		expect(await screen.findByText(tp(message))).toBeTruthy();
		expect(nextButton().disabled).toBe(true);
	});

	it('goes on without a GPU to a size that the server calls high-performance', async () => {
		capacity = { policy_ready: true, profiles: [{ domain_limit: 1, project_limit: 1, domain_available: 0, project_available: 0 }] };
		highPerformance = (vcpus) => vcpus === 16; // Another rule than the real one: the browser must not know it.
		open();
		expect(await screen.findByText(tp('warning.gpuInUse'))).toBeTruthy();
		await next('image');
		await selectImage('alpha');
		await waitFor(() => expect(stepName()).toBe('flavor'));
		await waitFor(() => expect(hint()).toBe(tp('missing.gpu')));
		expect(nextButton().disabled).toBe(true);
		const cores = await screen.findByRole('spinbutton', { name: tw('composer.cores') });
		await fireEvent.input(cores, { target: { value: '16' } });
		await fireEvent.blur(cores);
		await waitFor(() => expect(nextButton().disabled).toBe(false));
		mocks.post.mockImplementationOnce(async (_path, body, _token, _project, opts) => {
			opts.beforeDispatch();
			const result = { ...flavor('system', body), high_performance: true };
			saved = [result];
			return result;
		});
		await fireEvent.click(nextButton());
		await waitFor(() => expect(stepName()).toBe('network'));
	});

	it('says when the domain has reached the number of resident instances', async () => {
		preflight!.limit_reached = true;
		open();
		expect(await screen.findByText(tp('block.limit', { limit: 32 }))).toBeTruthy();
		expect(nextButton().disabled).toBe(true);
	});

	it('does not take a failed check as good news', async () => {
		capacity = null;
		quotas = {};
		preflight = null;
		open();
		expect(await screen.findByText(tp('warning.gpuUnknown'))).toBeTruthy();
		expect(screen.getByText(tp('warning.quotaUnknown'))).toBeTruthy();
		await toNetwork();
		expect(screen.getByText(tp('groups.unread'))).toBeTruthy();
		expect(screen.getByText(tp('warning.sshUnknown'))).toBeTruthy();
		expect(nextButton().disabled).toBe(false);
	});

	it('requires a security group that lets management SSH in', async () => {
		open();
		await toNetwork();
		expect(await screen.findByText(tp('block.sshClosed'))).toBeTruthy();
		expect(nextButton().disabled).toBe(true);
		await fireEvent.click(screen.getByRole('checkbox', { name: /^office/ }));
		expect(await screen.findByText(tp('warning.sshLimited'))).toBeTruthy();
		expect(nextButton().disabled).toBe(false);
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await waitFor(() => expect(screen.queryByText(tp('warning.sshLimited'))).toBeNull());
	});

	it('offers a private address only when the VPN can protect it, and asks the server about it', async () => {
		const view = open();
		await toNetwork();
		expect(screen.queryByRole('checkbox', { name: tv('create.vpnOnly') })).toBeNull();
		await view.rerender({ vpnAvailable: true });
		const box = await screen.findByRole<HTMLInputElement>('checkbox', { name: tv('create.vpnOnly') });
		expect(box.disabled).toBe(true);
		expect(document.getElementById(box.getAttribute('aria-describedby') ?? '')?.textContent).toBe(tv('create.vpnOnlyNeedsSetup'));
		await view.rerender({ vpnOnlyAvailable: true });
		privateOnly = { checked: true, refusal: 'gpu_vpn_security_group_open' };
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-alpha' } });
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await fireEvent.click(box);
		expect(await screen.findByText(tv('error.groupOpen'))).toBeTruthy();
		expect(mocks.get).toHaveBeenCalledWith(`${endpoint}/preflight/private-only?network_id=net-alpha&security_group=ssh`, 'access', 'alpha', expect.any(Object));
		expect(nextButton().disabled).toBe(true);
		// Afterglow brings its own group, so the default group without SSH is fine here.
		privateOnly = { checked: true, refusal: null };
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		expect(screen.queryByText(tp('block.sshClosed'))).toBeNull();
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Private station' } });
		await unprotected();
		await next('review');
		await fireEvent.click(nextButton());
		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		expect(mocks.post.mock.calls.at(-1)?.[1]).toMatchObject({ management: 'managed', network_id: 'net-alpha', vpn_only: true, security_groups: [] });
	});

	it('refuses a taken name and a disk that does not fit', async () => {
		open({ residents: [resident] });
		await toNetwork();
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		const name = screen.getByRole('textbox');
		expect(hint()).toBe(tp('missing.name'));
		await fireEvent.input(name, { target: { value: resident.name } });
		expect(hint()).toBe(tp('missing.nameTaken'));
		await fireEvent.input(name, { target: { value: 'Another' } });
		await unprotected();
		const disk = screen.getByRole('spinbutton');
		await fireEvent.input(disk, { target: { value: '8' } });
		expect(hint()).toBe(tp('missing.disk'));
		await fireEvent.input(disk, { target: { value: '460' } });
		expect(hint()).toBe(tp('missing.diskQuota'));
		expect(nextButton().disabled).toBe(true);
	});

	it('proposes protection for the boot disk, sends it only after the consent and remembers it', async () => {
		open();
		await toNetwork();
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Protected station' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '96' } });
		expect((await screen.findByRole<HTMLInputElement>('checkbox', { name: td('create.enable') })).checked).toBe(true);
		await screen.findByText(td('plan.fits'));
		expect(nextButton().disabled).toBe(true);
		expect(hint()).toBe(tp('missing.protection'));
		await fireEvent.input(screen.getByRole('spinbutton', { name: new RegExp(td('form.snapshotDaily')) }), { target: { value: '5' } });
		await fireEvent.click(screen.getByRole('checkbox', { name: td('form.consent') }));
		await next('review');
		expect(screen.getByText(`${td('form.snapshotDaily')}: 5 · ${td('form.backupWeekly')}: 2`)).toBeTruthy();
		await back('disk');
		expect((await screen.findByRole<HTMLInputElement>('spinbutton', { name: new RegExp(td('form.snapshotDaily')) })).value).toBe('5');
		expect(screen.getByRole<HTMLInputElement>('checkbox', { name: td('form.consent') }).checked).toBe(true);
		await next('review');
		await fireEvent.click(nextButton());
		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		expect(mocks.post.mock.calls.filter(([url]) => url.endsWith('/plan')).at(-1)?.[1]).toEqual({ snapshot_daily: 5, backup_weekly: 2, resident_ids: [], new_disk_gb: 96 });
		expect(mocks.post.mock.calls.find(([url]) => url === endpoint)?.[1].protection).toEqual({ snapshot_daily: 5, backup_weekly: 2, force: true });
	});

	it('does not go on with protection that the quota cannot hold', async () => {
		planFits = false;
		open();
		await toNetwork();
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Too large' } });
		await fireEvent.click(await screen.findByRole('checkbox', { name: td('form.consent') }));
		expect(await screen.findByText(td('error.quota'))).toBeTruthy();
		expect(nextButton().disabled).toBe(true);
		await unprotected();
		await next('review');
	});

	it('can create without protection when its settings cannot be read, and says so', async () => {
		protectionReadable = false;
		open();
		await toNetwork();
		await fireEvent.click(screen.getByRole('checkbox', { name: /^ssh/ }));
		await next('disk');
		await fireEvent.input(screen.getByRole('textbox', { name: tr('resident.name') }), { target: { value: 'Unprotected' } });
		expect(await screen.findByText(td('create.unavailable'))).toBeTruthy();
		await next('review');
		await fireEvent.click(nextButton());
		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		expect(mocks.post.mock.calls.find(([url]) => url === endpoint)?.[1]).not.toHaveProperty('protection');
	});

	it('keeps the request id when a lost answer is retried', async () => {
		const answer = mocks.post.getMockImplementation()!;
		let lost = true;
		mocks.post.mockImplementation(async (...args: unknown[]) => {
			if (args[0] === endpoint && lost) { lost = false; throw new Error('network'); }
			return answer(...args);
		});
		open();
		await toReview();
		await fireEvent.click(nextButton());
		await waitFor(() => expect(document.querySelector('[data-tour="gpu-create-body"]')!.textContent).toContain(tr('error.generic')));
		expect(gpuOperations.list).toHaveLength(0);
		await waitFor(() => expect(nextButton().disabled).toBe(false));
		await fireEvent.click(nextButton());
		await waitFor(() => expect(callbacks.onaccepted).toHaveBeenCalledOnce());
		const ids = mocks.post.mock.calls.filter(([path]) => path === endpoint).map(([, body]) => body.resident_id);
		expect(ids).toHaveLength(2);
		expect(new Set(ids).size).toBe(1);
	});

	it('asks before unsaved input is lost', async () => {
		render(ConfirmDialog);
		open();
		await next('image');
		await selectImage('alpha');
		await waitFor(() => expect(stepName()).toBe('flavor'));
		await fireEvent.click(cancelButton());
		expect(await screen.findByText(tp('leave.confirm'))).toBeTruthy();
		await stay();
		await waitFor(() => expect(screen.queryByText(tp('leave.confirm'))).toBeNull());
		expect(callbacks.onclose).not.toHaveBeenCalled();
		const cancel = vi.fn();
		hooks.leave?.({ cancel, willUnload: false, type: 'link', to: { url: new URL('http://localhost/dashboard') } });
		expect(cancel).toHaveBeenCalledOnce();
		expect(await screen.findByText(tp('leave.confirm'))).toBeTruthy();
		await stay();
		await waitFor(() => expect(screen.queryByText(tp('leave.confirm'))).toBeNull());
		await fireEvent.click(cancelButton());
		await fireEvent.click(await screen.findByRole('button', { name: tp('leave.action') }));
		await waitFor(() => expect(callbacks.onclose).toHaveBeenCalledOnce());
	});

	it('closes without a question when nothing was entered', async () => {
		open();
		await waitFor(() => expect(nextButton().disabled).toBe(false));
		await fireEvent.click(cancelButton());
		await waitFor(() => expect(callbacks.onclose).toHaveBeenCalledOnce());
	});

	it('copies the domain account and key', async () => {
		const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
		const writeText = vi.fn().mockResolvedValue(undefined);
		Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
		Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
		try {
			open();
			await toNetwork();
			expect(screen.getByText(t('management.managedHelp', { account: managementAccount }))).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: t('management.copyAccount') }));
			await fireEvent.click(screen.getByRole('button', { name: t('management.copyPublicKey') }));
			expect(writeText.mock.calls).toEqual([[managementAccount], [managementPublicKey]]);
		} finally {
			if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard);
			else Reflect.deleteProperty(navigator, 'clipboard');
			Reflect.deleteProperty(window, 'isSecureContext');
		}
	});
});
