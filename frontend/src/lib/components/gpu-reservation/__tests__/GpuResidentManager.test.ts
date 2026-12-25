import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
import { t as tc } from '$lib/i18n/ns/common';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tp } from '$lib/i18n/ns/gpu-protection';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import type { FlavorComposition, FlavorComposerSnapshot, FlavorOption } from '$lib/types/flavor';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import GpuResidentManager from '../GpuResidentManager.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({ api: mocks, ApiError: class ApiError extends Error {} }));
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

let saved: FlavorOption[];
let betaWrite: boolean;
function options(path: string, _token: string, project: string) {
	if (path.endsWith('composer-options')) return composerOptions();
	if (path.endsWith('/compositions')) return { items: saved };
	if (path.includes('/flavors?capacity=create')) return [flavor(`gpu-${project}`, { ...gpu, vcpus: 8, ram_mb: 16384 }), flavor(`cpu-${project}`, base)];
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
	if (path.endsWith('/quotas')) return { storage: { gigabytes: { limit: 500, in_use: mocks.post.mock.calls.some(([url]) => url === endpoint) ? 436 : 50 } } };
	throw new Error(`Unexpected path ${path}`);
}

beforeEach(() => {
	saved = [];
	betaWrite = true;
	mocks.get.mockReset().mockImplementation(async (...args: [string, string, string]) => options(...args));
	mocks.post.mockReset().mockImplementation(async (path, body, _token, _project, opts) => {
		if (path === endpoint) return {};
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
afterEach(() => { cleanup(); authReady.set(false); auth.set(initialAuth); });

const resident: ResidentInstance = {
	resident_id: 'resident-one', name: 'Lab station', project_id: 'alpha', instance_id: 'server-one',
	gpu_profile: 'H100', gpu_count: 2, status: 'error', ready: false, flavor_id: 'gpu-alpha',
	image_id: 'image-alpha', network_id: 'net-alpha', boot_volume_size_gb: 128,
	floating_ip: '203.0.113.4', last_error_code: 'gpu_resident_instance_missing',
};
const add = () => screen.getByRole<HTMLButtonElement>('button', { name: tr('resident.add') });
async function nameInput() { return await screen.findByRole<HTMLInputElement>('textbox', { name: tr('resident.name') }); }
async function selectProject(id: string) { await fireEvent.change(screen.getByRole('combobox', { name: t('column.project') }), { target: { value: id } }); }
async function selectGpu() {
	const trigger = await screen.findByRole('button', { name: tw('composer.gpuType') });
	await waitFor(() => expect(trigger.hasAttribute('disabled')).toBe(false));
	await fireEvent.click(trigger);
	await fireEvent.click(await screen.findByRole('option', { name: 'H100 h100' }));
}
async function selectImage(project: string) {
	await fireEvent.click(screen.getByRole('button', { name: tw('image.repositoryLabel', { name: `${project}-linux` }) }));
	await fireEvent.click(screen.getByRole('button', { name: tw('image.selectLabel', { name: `${project}-linux:v1` }) }));
}

describe('resident GPU manager', () => {
	it('does not render or load catalogs for a non-manager', () => {
		const { container } = render(GpuResidentManager, { residents: [resident], canManage: false, loading: false, onchanged: vi.fn() });
		expect(container.textContent.trim()).toBe('');
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('replaces project options and clears every chosen spec on project change', async () => {
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged: vi.fn() });
		await fireEvent.input(await nameInput(), { target: { value: 'Selected draft' } });
		await selectGpu();
		await selectImage('alpha');
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-alpha' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '64' } });
		await waitFor(() => expect(add().disabled).toBe(false));

		await selectProject('beta');
		await nameInput();
		for (const path of ['/api/v1/flavors?capacity=create', '/api/v1/images', '/api/v1/networks', '/api/v1/flavors/composer-options']) {
			expect(mocks.get).toHaveBeenCalledWith(path, 'access', 'beta', expect.any(Object));
		}
		expect(screen.getByRole('option', { name: 'beta network' })).toBeTruthy();
		expect(screen.queryByRole('option', { name: 'alpha network' })).toBeNull();
		expect(screen.queryByRole('button', { name: tw('image.repositoryLabel', { name: 'alpha-linux' }) })).toBeNull();
		expect((screen.getByRole('spinbutton', { name: t('create.disk') }) as HTMLInputElement).value).toBe('20');
		expect(screen.getByText(t('create.gpuRequired'))).toBeTruthy();
		expect(add().disabled).toBe(true);
	});

	it('saves the GPU composition and registers the instance in the selected project with a root volume', async () => {
		const onchanged = vi.fn();
		auth.update(value => ({ ...value, canWrite: false }));
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged });
		await nameInput();
		await selectProject('beta');
		await fireEvent.input(await nameInput(), { target: { value: 'Render station' } });
		await selectGpu();
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.cores') }), { target: { value: '6' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.ram') }), { target: { value: '8' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: tw('composer.gpuCount') }), { target: { value: '2' } });
		await selectImage('beta');
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-beta' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '96' } });
		await waitFor(() => expect(add().disabled).toBe(false));
		await fireEvent.click(add());
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());

		const [published, registered] = mocks.post.mock.calls;
		expect(published).toEqual([expect.stringMatching(/^\/api\/v1\/flavors\/compositions\?operation_id=/), { vcpus: 6, ram_mb: 8192, gpu_profile_id: 'h100', gpu_count: 2 }, 'access', 'beta', expect.any(Object)]);
		const residentId = registered[1].resident_id;
		expect(residentId).toMatch(/^[0-9a-f-]{36}$/);
		expect(registered).toEqual([endpoint, {
			resident_id: residentId, management: 'managed', name: 'Render station', flavor_id: 'managed-native', image_id: 'image-beta', network_id: 'net-beta',
			boot_volume_size_gb: 96, availability_zone: null, security_groups: [],
		}, 'access', 'beta', expect.objectContaining({ idempotencyKey: residentId })]);
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/flavors?capacity=create', 'access', 'beta', expect.objectContaining({ refresh: true }));
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/dashboard/quotas', 'access', 'beta', expect.objectContaining({ refresh: true }));
		expect(screen.getByRole<HTMLInputElement>('spinbutton', { name: tw('composer.cores') }).value).toBe('2');
		expect(screen.getByRole<HTMLInputElement>('spinbutton', { name: tw('composer.ram') }).value).toBe('1');
		expect(screen.getByRole<HTMLInputElement>('spinbutton', { name: tw('composer.gpuCount') }).value).toBe('0');
		expect(screen.getByText(t('create.gpuRequired'))).toBeTruthy();
		expect((await nameInput()).disabled).toBe(false);
		expect((await nameInput()).value).toBe('');
		expect(screen.getByRole<HTMLSelectElement>('combobox', { name: t('column.project') }).value).toBe('beta');
		expect(screen.getByRole<HTMLSelectElement>('combobox', { name: tw('config.network.label') }).value).toBe('net-beta');
		expect(screen.getByRole<HTMLInputElement>('spinbutton', { name: t('create.disk') }).value).toBe('96');
		await fireEvent.input(await nameInput(), { target: { value: 'Second station' } });
		await selectGpu();
		expect(add().disabled).toBe(true);
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '64' } });
		await waitFor(() => expect(add().disabled).toBe(false));
	});

	it('does not confuse the active project write grant with a read-only target', async () => {
		betaWrite = false;
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged: vi.fn() });
		await nameInput();
		await selectProject('beta');
		expect(await screen.findByText(t('create.readOnly'))).toBeTruthy();
		expect(screen.queryByRole('button', { name: tr('resident.add') })).toBeNull();
	});

	it('links a usable instance in the selected project without sending managed creation fields', async () => {
		const onchanged = vi.fn();
		render(GpuResidentManager, {
			residents: [{ ...resident, management: 'linked' }], managementAccount, managementPublicKey,
			canManage: true, loading: false, onchanged,
		});
		await fireEvent.click(screen.getByRole('radio', { name: t('management.linked') }));
		await screen.findByRole('option', { name: /alpha GPU/ });
		await selectProject('beta');
		const picker = await screen.findByRole<HTMLSelectElement>('combobox', { name: t('management.instance') });
		const choices = within(picker);
		expect(choices.getByRole('option', { name: 'beta GPU · GPU H100 · 203.0.113.10 · ACTIVE' })).toBeTruthy();
		expect(choices.getByRole('option', { name: 'Provider GPU · GPU H100 · 203.0.113.11 · ACTIVE' })).toBeTruthy();
		expect(choices.queryByRole('option', { name: /alpha GPU|Already linked|Stopped GPU|Busy GPU|GPU without address|Private GPU/ })).toBeNull();
		expect(mocks.get).toHaveBeenCalledWith('/api/v1/instances', 'access', 'beta', expect.objectContaining({ refresh: true }));
		expect(mocks.get).not.toHaveBeenCalledWith('/api/v1/images', 'access', 'beta', expect.anything());
		expect(screen.queryByRole('textbox', { name: tr('resident.name') })).toBeNull();

		const account = screen.getByRole<HTMLInputElement>('textbox', { name: t('management.sshUser') });
		const link = screen.getByRole<HTMLButtonElement>('button', { name: t('management.link') });
		expect(account.value).toBe(managementAccount);
		await fireEvent.change(picker, { target: { value: 'server-beta' } });
		await fireEvent.input(account, { target: { value: 'INVALID' } });
		expect(link.disabled).toBe(true);
		await fireEvent.input(account, { target: { value: 'gpu-admin' } });
		expect(link.disabled).toBe(false);
		await fireEvent.click(link);
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());

		const residentId = mocks.post.mock.calls[0]?.[1].resident_id;
		expect(residentId).toMatch(/^[0-9a-f-]{36}$/);
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith(endpoint, {
			resident_id: residentId, management: 'linked', instance_id: 'server-beta', ssh_user: 'gpu-admin',
		}, 'access', 'beta', expect.objectContaining({ idempotencyKey: residentId }));
		expect(account.value).toBe(managementAccount);
		expect(choices.queryByRole('option', { name: /beta GPU/ })).toBeNull();
	});

	it('offers private instances only while the VPN can limit access', async () => {
		const props = { residents: [], managementAccount, managementPublicKey, canManage: true, loading: false, onchanged: vi.fn() };
		const { rerender } = render(GpuResidentManager, { ...props, vpnAvailable: true });
		const vpnOnly = await screen.findByRole<HTMLInputElement>('checkbox', { name: tv('create.vpnOnly') });
		expect(vpnOnly.checked).toBe(false);
		await rerender({ ...props, vpnAvailable: false });
		expect(screen.queryByRole('checkbox', { name: tv('create.vpnOnly') })).toBeNull();
		await fireEvent.click(screen.getByRole('radio', { name: t('management.linked') }));
		await screen.findByRole('option', { name: /alpha GPU/ });
		expect(screen.queryByRole('option', { name: /Private GPU/ })).toBeNull();
		await rerender({ ...props, vpnAvailable: true });
		expect(screen.getByRole('option', { name: new RegExp(`Private GPU.*${tv('create.privateAddress', { address: '10.0.0.5' }).replace(/[()]/g, '\\$&')}`) })).toBeTruthy();
	});

	it('asks for a VPN-only instance only when the manager chose it', async () => {
		const onchanged = vi.fn();
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged, vpnAvailable: true, vpnOnlyAvailable: true });
		await fireEvent.input(await nameInput(), { target: { value: 'Private station' } });
		await selectGpu();
		await selectImage('alpha');
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-alpha' } });
		await fireEvent.click(screen.getByRole('checkbox', { name: tv('create.vpnOnly') }));
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '96' } });
		await waitFor(() => expect(add().disabled).toBe(false));
		await fireEvent.click(add());
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
		expect(mocks.post.mock.calls.at(-1)?.[1]).toMatchObject({ management: 'managed', network_id: 'net-alpha', vpn_only: true });
		expect(screen.getByRole<HTMLInputElement>('checkbox', { name: tv('create.vpnOnly') }).checked).toBe(false);
	});

	it('explains why private instances cannot be created before the management network is set up', async () => {
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged: vi.fn(), vpnAvailable: true });
		const vpnOnly = await screen.findByRole<HTMLInputElement>('checkbox', { name: tv('create.vpnOnly') });
		expect(vpnOnly.disabled).toBe(true);
		expect(document.getElementById(vpnOnly.getAttribute('aria-describedby') ?? '')?.textContent).toBe(tv('create.vpnOnlyNeedsSetup'));
	});

	it('shows an instance that waits for a person as an error and a private address as private', () => {
		render(GpuResidentManager, {
			residents: [
				{ ...resident, status: 'starting', last_error_code: 'gpu_resident_ssh_port_closed' },
				{ ...resident, resident_id: 'two', name: 'Private lab', status: 'ready', ready: true, last_error_code: null, floating_ip: '192.168.0.20', private_only: true },
			],
			canManage: true, loading: false, onchanged: vi.fn(),
		});
		const table = within(screen.getByRole('table', { name: tr('resident.title') }));
		expect(table.getByText(tr('resident.status.error'))).toBeTruthy();
		expect(table.queryByText(tr('resident.status.starting'))).toBeNull();
		expect(table.getByText(tv('error.sshClosed'))).toBeTruthy();
		// The advice to remove it and add it again is wrong here: it continues once the port is open.
		expect(table.queryByText(tr('resident.needsAttention'))).toBeNull();
		expect(table.getByText(tv('create.privateAddress', { address: '192.168.0.20' }))).toBeTruthy();
	});

	it('displays and copies the domain account and key in either management mode', async () => {
		const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
		const writeText = vi.fn().mockResolvedValue(undefined);
		Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
		try {
			render(GpuResidentManager, { residents: [], managementAccount, managementPublicKey, canManage: true, loading: false, onchanged: vi.fn() });
			expect(screen.getByText(managementAccount, { exact: true })).toBeTruthy();
			expect(screen.getByText(managementPublicKey, { exact: true })).toBeTruthy();
			expect(screen.getByText(t('management.managedHelp', { account: managementAccount }))).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: t('management.copyAccount') }));
			await fireEvent.click(screen.getByRole('radio', { name: t('management.linked') }));
			expect(screen.getByText(t('management.linkedHelp', { account: managementAccount }))).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: t('management.copyPublicKey') }));
			expect(writeText.mock.calls).toEqual([[managementAccount], [managementPublicKey]]);
			expect(mocks.post).not.toHaveBeenCalled();
		} finally {
			if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard);
			else Reflect.deleteProperty(navigator, 'clipboard');
		}
	});

	it('explains SSH readiness errors and confirms unlinking without deleting the instance', async () => {
		render(ConfirmDialog);
		render(GpuResidentManager, {
			residents: [{ ...resident, management: 'linked', status: 'starting', last_error_code: 'gpu_resident_management_ssh_unavailable' }],
			canManage: true, loading: false, onchanged: vi.fn(),
		});
		const table = within(screen.getByRole('table', { name: tr('resident.title') }));
		expect(table.getByText(t('management.linked'))).toBeTruthy();
		expect(table.getByText(tr('resident.status.starting'))).toBeTruthy();
		expect(table.getByText(tr('error.gpu_resident_management_ssh_unavailable'))).toBeTruthy();
		expect(table.queryByText('gpu_resident_management_ssh_unavailable')).toBeNull();
		await fireEvent.click(table.getByRole('button', { name: `${t('management.unlink')} ${resident.name}` }));
		expect(screen.getByText(t('management.unlinkConfirm', { name: resident.name }))).toBeTruthy();
		expect(screen.queryByRole('dialog', { name: tp('removal.title', { name: resident.name }) })).toBeNull();
		expect(screen.queryByText(tp('removal.deleteOption'))).toBeNull();
		await fireEvent.input(screen.getByRole('textbox', { name: tc('confirmText.label') }), { target: { value: resident.name } });
		await fireEvent.click(screen.getByRole('button', { name: tc('actions.confirm') }));
		await waitFor(() => expect(mocks.delete).toHaveBeenCalledExactlyOnceWith(`${endpoint}/resident-one`, 'access', 'alpha'));
	});

	it('links ready and pending residents to GPU details and displays manager metadata', async () => {
		const pending = { ...resident, resident_id: 'resident-pending', instance_id: null, name: 'Pending station', status: 'pending' };
		render(GpuResidentManager, { residents: [resident, pending], canManage: true, loading: false, onchanged: vi.fn() });
		const table = within(screen.getByRole('table', { name: tr('resident.title') }));
		const readyRow = within((await table.findByRole('rowheader', { name: 'Lab station' })).closest('tr')!);
		await readyRow.findByText('alpha-linux:v1');
		for (const text of ['Research', 'H100 × 2', 'alpha network', '203.0.113.4', 'gpu_resident_instance_missing', tr('resident.status.error')]) {
			expect(readyRow.getByText(text)).toBeTruthy();
		}
		expect(readyRow.getByText(new RegExp(t('row.cpu', { value: '8' })))).toBeTruthy();
		expect(readyRow.getByText(new RegExp(t('row.ram', { value: '16' })))).toBeTruthy();
		expect(readyRow.getByText(new RegExp(t('row.disk', { value: '128' })))).toBeTruthy();
		const detail = '/dashboard/compute/gpu-reservations/resident/resident-one';
		expect(readyRow.getByRole('link', { name: 'Lab station' }).getAttribute('href')).toBe(detail);
		expect(readyRow.getByRole('link', { name: `${t('detail.action')}: Lab station` }).getAttribute('href')).toBe(detail);
		expect(table.getByRole('link', { name: 'Pending station' }).getAttribute('href')).toBe('/dashboard/compute/gpu-reservations/resident/resident-pending');
	});

	it('requires the exact instance name before calling remove, and keeps the boot disk', async () => {
		const onchanged = vi.fn();
		mocks.get.mockImplementation(async (...args: [string, string, string]) => args[0] === `${endpoint}/resident-one/removal` ? {
			project_id: 'alpha', confirmation_name: 'Lab station', can_delete_disk: true, kept_name: 'Lab station-boot-removed-20261225-disk',
			boot_volume: { id: 'disk', name: 'Lab station-boot-3f2a', size_gb: 1000 }, snapshots: [], backups: [],
		} : options(...args));
		render(GpuResidentManager, { residents: [resident], canManage: true, loading: false, onchanged });
		await fireEvent.click(screen.getByRole('button', { name: `${tr('resident.remove')} Lab station` }));
		const dialog = within(await screen.findByRole('dialog', { name: tp('removal.title', { name: 'Lab station' }) }));
		await dialog.findByText(tp('removal.kept', { disk: 'Lab station-boot-3f2a', size: '1,000', project: 'Research' }));
		const input = dialog.getByRole('textbox');
		const confirm = dialog.getByRole<HTMLButtonElement>('button', { name: tp('removal.submitKeep') });
		await fireEvent.input(input, { target: { value: 'Lab' } });
		expect(confirm.disabled).toBe(true);
		expect(mocks.delete).not.toHaveBeenCalled();
		await fireEvent.input(input, { target: { value: 'Lab station' } });
		await fireEvent.click(confirm);
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
		expect(mocks.delete).toHaveBeenCalledExactlyOnceWith(`${endpoint}/resident-one`, 'access', 'alpha', { jsonBody: { delete_boot_disk: false } });
	});

	it('proposes protection for a new instance and sends it only after the consent', async () => {
		const plan = { projects: [{ project_id: 'alpha', fits: true, rows: [] }], refused: [], fits: true };
		mocks.get.mockImplementation(async (...args: [string, string, string]) => args[0].endsWith('/resident-protection') ? {
			defaults: { snapshot_daily: 3, backup_weekly: 2 }, window: { start: '07:00', end: '23:00', timezone: 'Asia/Seoul' }, residents: [],
		} : options(...args));
		mocks.post.mockImplementation(async (path, body, _token, _project, opts) => {
			if (path.endsWith('/resident-protection/plan')) return plan;
			if (path === endpoint) return {};
			opts.beforeDispatch();
			saved = [flavor('managed-native', body)];
			return saved[0];
		});
		const onchanged = vi.fn();
		render(GpuResidentManager, { residents: [], canManage: true, loading: false, onchanged });
		await fireEvent.input(await nameInput(), { target: { value: 'Protected station' } });
		await selectGpu();
		await selectImage('alpha');
		await fireEvent.change(screen.getByRole('combobox', { name: tw('config.network.label') }), { target: { value: 'net-alpha' } });
		await fireEvent.input(screen.getByRole('spinbutton', { name: t('create.disk') }), { target: { value: '96' } });
		expect((await screen.findByRole<HTMLInputElement>('checkbox', { name: tp('create.enable') })).checked).toBe(true);
		await screen.findByText(tp('plan.fits'));
		expect(add().disabled).toBe(true);
		await fireEvent.click(screen.getByRole('checkbox', { name: tp('form.consent') }));
		await waitFor(() => expect(add().disabled).toBe(false));
		await fireEvent.click(add());
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
		expect(mocks.post.mock.calls.filter(([url]) => url.endsWith('/plan')).at(-1)?.[1]).toEqual({ snapshot_daily: 3, backup_weekly: 2, resident_ids: [], new_disk_gb: 96 });
		expect(mocks.post.mock.calls.find(([url]) => url === endpoint)?.[1].protection).toEqual({ snapshot_daily: 3, backup_weekly: 2, force: true });
	});
});
