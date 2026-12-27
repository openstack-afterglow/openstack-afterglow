import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-package-requests';
import { t as tp } from '$lib/i18n/ns/gpu-packages';
import {
	analysisWarningText, callErrorText, packageRequestErrorText, placeBody, requestStateText, signatureText,
	type ManagedPackageRequest, type PackageInventory as Inventory, type PackageRequestRow, type RepositoryAnalysis, type SimulationDetail,
} from '$lib/utils/gpuPackageRequests';
import PackageChange from '../PackageChange.svelte';
import PackageInventory from '../PackageInventory.svelte';
import PackageRequestQueue from '../PackageRequestQueue.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const confirmDialog = vi.hoisted(() => vi.fn());
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog }));

const base = '/api/v1/gpu-reservations/resident-packages';
const FINGERPRINT = '9DC858229FC7DD38854AE2D88D81803C0EBFCD88';
const booking = { id: 'booking-1', user: 'researcher', status: 'active', starts_at: '2026-12-25T09:00:00Z', ends_at: '2026-12-25T11:00:00Z' };
const inventory: Inventory = {
	resident_id: 'a', name: 'Lab A', manager: true, supported: true, checked: true, os: { id: 'ubuntu', version: '24.04' }, kernel: '6.8.0-1-generic',
	reboot_required: true, updated_at: '2026-12-25T08:00:00Z', outdated: false, statement: 'security', totals: { pending: 3, security: 1, held: 1 },
	installed_total: 900, available_total: 70000, held: ['nvidia-driver-550'], messages: [],
	known_sources: [{ id: 'docker', title: 'Docker Engine', owner: 'Docker, Inc.', uri: 'https://download.docker.com/linux/ubuntu', docs: '' }],
	upgradable: [
		{ name: 'openssl', old: '3.0.1', new: '3.0.2', security: true, hold: null, origin: 'archive.ubuntu.com noble-security/main' },
		{ name: 'htop', old: '3.2', new: '3.3', security: false, hold: null, origin: 'archive.ubuntu.com noble-updates/main' },
		{ name: 'nvidia-driver-550', old: '550.1', new: '550.2', security: false, hold: 'protected' },
	],
	sources: [
		{ uri: 'http://archive.ubuntu.com/ubuntu', vendor: 'Ubuntu', path: '/etc/apt/sources.list', enabled: true, public: true, suites: [{ name: 'noble', result: 'ok', priority: 500 }], parts: ['main'], architectures: [], key_file: '/usr/share/keyrings/x.gpg', keys: [], managed: null },
		{ uri: 'https://download.docker.com/linux/ubuntu', path: '/etc/apt/sources.list.d/afterglow-docker.sources', enabled: true, public: true, suites: [{ name: 'noble', result: 'failed', priority: 100 }], parts: ['stable'], architectures: ['amd64'], keys: [{ fingerprint: FINGERPRINT, user_ids: ['Docker Release'] }], managed: { name: 'docker', intact: true, added_at: '' } },
	],
};
const analysis: RepositoryAnalysis = {
	id: 'analysis-1', cached: false, created_at: '2026-12-25T08:00:00Z', kind: 'known', address: 'https://download.docker.com/linux/ubuntu', title: 'Docker Engine',
	owner: 'Docker, Inc.', docs: null, uri: 'https://download.docker.com/linux/ubuntu', suite: 'noble', parts: ['stable'], known: 'docker', key_url: null,
	target: { os: 'ubuntu', version: '24.04', codename: 'noble', architecture: 'amd64' }, keys: [{ fingerprint: FINGERPRINT, user_ids: ['Docker Release'] }],
	expected: { fingerprints: [FINGERPRINT] }, signature: 'valid', signer: FINGERPRINT, release: { date: '2026-12-20T00:00:00Z', architectures: ['amd64'], origin: 'Docker' },
	packages: [{ name: 'docker-ce-cli', installed: null, versions: [{ version: '5:29.0', depends: ['libc6 (>= 2.34)'], size: 16_000_000, description: 'Docker CLI' }] }],
	package_count: 300, replaces: [{ name: 'containerd.io', installed: '1.7', version: '2.0' }], replaces_total: 1,
	warnings: [{ code: 'replaces_gpu', names: ['nvidia-x'], blocking: false }], usable: true,
};
const template = {
	id: 'template-1', version: 2, name: 'Docker Engine', description: 'Docker CLI',
	packages: ['docker-ce-cli'], fingerprint: FINGERPRINT, confirmed_at: '2026-12-25T08:00:00Z',
};
const simulated: SimulationDetail = {
	id: 'check-1', resident_id: 'a', kind: 'check', status: 'succeeded', step: 'running', phase: null, error_code: null, cancel_requested: false,
	request: { update: 'none', packages: ['docker-ce-cli'], include_gpu: false, removals: [] }, actor: 'manager', created_at: '', started_at: null, finished_at: null,
	report: { os: null, kernel: null, totals: null, steps: { install: { state: 'planned', code: null } }, warnings: [], gpu: null, gpu_before: null, reboot_required: false },
	pending: [], changed: [], removals: [], blocked: [], unknown: [], log: '', digest: 'd'.repeat(64),
	plan: [{ step: 'install', action: 'install', name: 'docker-ce-cli', old: null, new: '5:29.0' }],
	affects_normal: [{ name: 'containerd.io', old: '1.7', new: '2.0' }], space_kib: { install: { download: 1024, installed: 2048 } },
};
const own: PackageRequestRow = {
	id: 'request-1', resident_id: 'a', name: 'Lab A', state: 'requested', packages: ['docker-ce-cli', 'htop'],
	repository: { kind: 'known', address: 'docker', suite: '', parts: [], key_url: '' }, reason: 'for the course', approved_packages: null, decision_note: null,
	error_code: null, created_at: '2026-12-25T07:00:00Z', decided_at: null, updated_at: '2026-12-25T07:00:00Z', can_cancel: true,
};
const managed: ManagedPackageRequest = { ...own, user: 'Alice', decided_by: null, operation_id: null, booking: { status: 'active', starts_at: booking.starts_at, ends_at: booking.ends_at } };

let answers: Record<string, unknown>;
let posts: Record<string, unknown>;
const props = { token: 'test', projectId: 'project' };
const button = (name: string | RegExp, scope: HTMLElement = document.body) => within(scope).getByRole('button', { name }) as HTMLButtonElement;
const box = (name: string | RegExp) => screen.getByRole('checkbox', { name }) as HTMLInputElement;
const refusal = (code: string, status = 409) => new ApiError(status, `gpu_resident_packages_${code}`);

function reply(table: Record<string, unknown>, url: string): unknown {
	const path = url.slice(base.length).split('?')[0];
	const value = table[path];
	if (value instanceof Error) throw value;
	if (value === undefined) throw new Error(`unexpected request ${path}`);
	return value;
}

beforeEach(() => {
	vi.resetAllMocks();
	answers = {
		'/instances/a': inventory, '/templates': { items: [template], next_offset: null }, '/requests/mine': { items: [] }, '/requests': { items: [managed] }, '/check-1': simulated,
		'': { instances: [{ resident_id: 'a', name: 'Lab A', affected: [booking], removals: [], blocker: null }], max_packages: 32 },
		'/run-1': { ...simulated, id: 'run-1', kind: 'run', changed: [{ action: 'installed', name: 'docker-ce-cli', old: null, new: '5:29.0' }] },
		'/instances/a/search': { items: [{ name: 'btop', version: '1.3', installed: null, update: null, held: false }], total: 1, offset: 0 },
	};
	posts = {
		'/analysis': analysis, '/check': { items: [{ resident_id: 'a', operation: simulated, error_code: null }] }, '/requests/request-1/check': simulated,
		'/requests/request-1/approve': { ...simulated, id: 'run-1', status: 'working' }, '/requests/request-1/reject': managed, '/requests/request-1/cancel': own,
		'/requests': own, '/run': { items: [{ resident_id: 'a', operation: { ...simulated, id: 'run-1', status: 'working' }, error_code: null }] }, '/source': simulated,
	};
	api.get.mockImplementation(async (url: string) => reply(answers, url));
	api.post.mockImplementation(async (url: string) => reply(posts, url));
	confirmDialog.mockResolvedValue(true);
});
afterEach(cleanup);

const lastBody = (path: string) => api.post.mock.calls.filter(([url]) => url === base + path).at(-1)?.[1];

describe('package view', () => {
	it('says whether updates are needed and shows versions, origin, security and what is kept', async () => {
		render(PackageInventory, { residentId: 'a', ...props });
		await screen.findByText(t('state.security', { pending: 3, security: 1 }));
		expect(screen.getByText('openssl')).toBeTruthy();
		expect(screen.getByText('archive.ubuntu.com noble-security/main')).toBeTruthy();
		expect(screen.getByText(tp('hold.protected'))).toBeTruthy();
		expect(screen.getByText(tp('row.reboot'))).toBeTruthy();
		await fireEvent.click(box(t('list.securityOnly')));
		expect(screen.queryByText('htop')).toBeNull();
	});

	it('searches available packages on the server and pages hundreds of updates', async () => {
		answers['/instances/a'] = { ...inventory, upgradable: Array.from({ length: 430 }, (_, index) => ({ name: `pkg-${String(index).padStart(3, '0')}`, old: '1', new: '2', security: false, hold: null })) };
		render(PackageInventory, { residentId: 'a', ...props });
		await screen.findByText('pkg-000');
		expect(screen.queryByText('pkg-050')).toBeNull();
		await fireEvent.input(screen.getByRole('searchbox', { name: t('list.search') }), { target: { value: 'pkg-42' } });
		expect(screen.getByText('pkg-429')).toBeTruthy();
		await fireEvent.click(button(t('list.available', { count: '70,000' })));
		await screen.findByText('btop');
		expect(api.get.mock.calls.some(([url]) => url.includes('/search?list=available&q=pkg-42&offset=0'))).toBe(true);
	});

	it('offers a change only for repositories that Afterglow added, after a question', async () => {
		render(PackageInventory, { residentId: 'a', ...props });
		await fireEvent.click(await screen.findByRole('button', { name: t('list.sources', { count: 2 }) }));
		expect(screen.getAllByRole('button', { name: new RegExp(`^${t('source.remove')}`) })).toHaveLength(1);
		expect(screen.getByText(t('source.failed'))).toBeTruthy();
		expect(screen.getByText(t('source.http'))).toBeTruthy();
		confirmDialog.mockResolvedValueOnce(false);
		await fireEvent.click(button(`${t('source.remove')}: docker`));
		expect(api.post).not.toHaveBeenCalled();
		await fireEvent.click(button(`${t('source.remove')}: docker`));
		await waitFor(() => expect(lastBody('/source')).toEqual({ resident_id: 'a', source: 'docker', action: 'remove' }));
	});

	it('lets a person with a booking only look and ask', async () => {
		answers['/instances/a'] = { ...inventory, manager: false, sources: [{ private: true, suites: [{ name: '', result: 'ok' }] }] };
		render(PackageInventory, { residentId: 'a', ...props });
		await fireEvent.click(await screen.findByRole('button', { name: t('request') }));
		expect(screen.queryByRole('button', { name: tp('check') })).toBeNull();
		expect(screen.queryByRole('button', { name: t('install') })).toBeNull();
		const dialog = await screen.findByRole('dialog', { name: t('request') });
		await fireEvent.input(within(dialog).getByRole('textbox', { name: new RegExp(tp('packages')) }), { target: { value: 'docker-ce-cli' } });
		await within(dialog).findByRole('option', { name: 'Docker Engine · v2' });
		await fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: template.id } });
		await fireEvent.click(button(t('request.send'), dialog));
		expect(api.post).not.toHaveBeenCalled(); // The purpose is missing.
		await fireEvent.input(within(dialog).getByRole('textbox', { name: new RegExp(t('request.reason').replace('?', '\\?')) }), { target: { value: 'for the course' } });
		await fireEvent.click(button(t('request.send'), dialog));
		await waitFor(() => expect(lastBody('/requests')).toEqual({
			resident_id: 'a', template: { id: template.id, version: template.version }, reason: 'for the course',
		}));
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
	});

	it('shows nothing without a booking, but own requests stay visible and can be cancelled', async () => {
		answers['/instances/a'] = refusal('not_found', 404);
		const { container, unmount } = render(PackageInventory, { residentId: 'a', ...props });
		await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
		expect(container.textContent?.trim()).toBe('');
		unmount();
		answers['/requests/mine'] = { items: [own, { ...own, id: 'other', resident_id: 'b' }] };
		render(PackageInventory, { residentId: 'a', ...props });
		await screen.findByText(requestStateText('requested'));
		await fireEvent.click(button(new RegExp(`^${t('request.cancel')}`)));
		await waitFor(() => expect(api.post).toHaveBeenCalledWith(`${base}/requests/request-1/cancel`, {}, 'test', 'project'));
	});

	it('says that another system is not supported', async () => {
		answers['/instances/a'] = { ...inventory, supported: false, os: { id: 'rocky', version: '9' } };
		render(PackageInventory, { residentId: 'a', ...props });
		await screen.findByText(new RegExp('rocky 9'));
		expect(screen.queryByRole('button', { name: t('install') })).toBeNull();
	});
});

describe('deciding a request', () => {
	const review = () => render(PackageChange, { resident: { id: 'a', name: 'Lab A' }, request: managed, onclose: vi.fn(), ...props });

	async function simulate(): Promise<void> {
		await fireEvent.click(button(t('change.simulate')));
		await screen.findByText(tp('run.plan', { count: 1 }));
	}

	it('needs a simulation and booking agreement and approves exactly what was shown', async () => {
		review();
		const approve = () => button(t('change.approve'));
		await fireEvent.click(box('htop'));
		await simulate();
		expect(lastBody('/requests/request-1/check')).toEqual({ packages: ['docker-ce-cli'], include_gpu: false });
		expect(screen.getByText(t('change.services'), { exact: false })).toBeTruthy();
		expect(screen.getByText(t('change.affectsNormal'))).toBeTruthy();
		expect(approve().disabled).toBe(true);
		await fireEvent.click(box(tp('bookings.agree')));
		expect(approve().disabled).toBe(false);
		await fireEvent.click(approve());
		await screen.findByText(new RegExp(tp('status.succeeded')));
		expect(lastBody('/requests/request-1/approve')).toEqual({ check_id: 'check-1', digest: 'd'.repeat(64), affected_ids: ['booking-1'], removals: [] });
	});

	it('makes the simulation void when anything is changed after it', async () => {
		review();
		await simulate();
		await fireEvent.click(box(tp('bookings.agree')));
		await fireEvent.click(box(tp('includeGpu')));
		expect(screen.getByText(t('change.stale'))).toBeTruthy();
		expect(button(t('change.approve')).disabled).toBe(true);
		expect(button(t('change.simulate')).disabled).toBe(false);
	});

	it('reports removals but does not allow approving them', async () => {
		answers['/check-1'] = { ...simulated, removals: [{ step: 'install', name: 'old-top' }] };
		answers[''] = { instances: [{ resident_id: 'a', affected: [] }], max_packages: 32 };
		review();
		await simulate();
		expect(screen.getByText('old-top')).toBeTruthy();
		expect(button(t('change.approve')).disabled).toBe(true);
	});

	it('shows a changed plan and asks for another look', async () => {
		posts['/requests/request-1/approve'] = refusal('plan_changed');
		review();
		await simulate();
		await fireEvent.click(box(tp('bookings.agree')));
		await fireEvent.click(button(t('change.approve')));
		await screen.findByText(tp('error.changed'));
	});

	it('previews exactly the requested approved template without fetching a key', async () => {
		render(PackageChange, { resident: { id: 'a', name: 'Lab A' }, request: { ...managed, repository: null, template }, onclose: vi.fn(), ...props });
		expect(screen.getByText('Docker Engine · v2')).toBeTruthy();
		await simulate();
		expect(lastBody('/requests/request-1/check')).toEqual({ include_gpu: false });
		expect(api.post.mock.calls.some(([url]) => url.endsWith('/analysis'))).toBe(false);
	});

	it('rejects with a reason, also after the booking has ended', async () => {
		const onclose = vi.fn();
		render(PackageChange, { resident: { id: 'a', name: 'Lab A' }, request: { ...managed, booking: null }, onclose, ...props });
		expect(screen.getByText(t('queue.bookingEnded'))).toBeTruthy();
		await fireEvent.click(button(t('change.reject')));
		expect(button(t('change.reject')).disabled).toBe(true);
		await fireEvent.input(screen.getByRole('textbox', { name: new RegExp(t('change.rejectReason')) }), { target: { value: 'Use the module' } });
		await fireEvent.click(button(t('change.reject')));
		await waitFor(() => expect(onclose).toHaveBeenCalled());
		expect(lastBody('/requests/request-1/reject')).toEqual({ reason: 'Use the module' });
	});
});

describe('direct installation', () => {
	it('sends the approved template ID and version instead of repository data', async () => {
		render(PackageChange, { resident: { id: 'a', name: 'Lab A' }, onclose: vi.fn(), ...props });
		await screen.findByRole('option', { name: 'Docker Engine · v2' });
		await fireEvent.change(screen.getByRole('combobox', { name: t('template.choice') }), { target: { value: template.id } });
		await fireEvent.click(button(t('change.simulate')));
		await screen.findByText(tp('run.plan', { count: 1 }));
		expect(lastBody('/check')).toMatchObject({ template: { id: template.id, version: 2 }, resident_ids: ['a'] });
	});

	it('installs packages of the distribution without any repository', async () => {
		render(PackageChange, { resident: { id: 'a', name: 'Lab A' }, onclose: vi.fn(), ...props });
		expect(button(t('change.simulate')).disabled).toBe(true);
		await fireEvent.input(screen.getByRole('textbox', { name: tp('packages') }), { target: { value: 'docker-ce-cli' } });
		await fireEvent.click(button(t('change.simulate')));
		await screen.findByText(tp('run.plan', { count: 1 }));
		expect(lastBody('/check')).toEqual({ resident_ids: ['a'], update: 'none', packages: ['docker-ce-cli'], include_gpu: false });
		await fireEvent.click(box(tp('bookings.agree')));
		await fireEvent.click(button(t('change.install')));
		await waitFor(() => expect(lastBody('/run')).toEqual({ instances: [{ resident_id: 'a', check_id: 'check-1', digest: 'd'.repeat(64), affected_ids: ['booking-1'], removals: [] }] }));
	});
});

describe('queue of managers', () => {
	it('shows who asks for what and opens the review', async () => {
		answers['/requests'] = { items: [managed, { ...managed, id: 'done', state: 'rejected', decided_by: 'Kim', decision_note: 'No' }] };
		render(PackageRequestQueue, props);
		await waitFor(() => expect(screen.getAllByText(new RegExp('Lab A · Alice'))).toHaveLength(2));
		expect(screen.getByText(t('queue.decided', { count: 1 }))).toBeTruthy();
		await fireEvent.click(button(new RegExp(`^${t('queue.review')}`)));
		await screen.findByRole('dialog', { name: t('change.request', { user: 'Alice' }) });
	});
});

describe('texts', () => {
	it('names every signature state, warning and refusal, and never shows a code', () => {
		for (const state of ['valid', 'unsigned', 'invalid', 'expired', 'revoked', 'weak', 'no_key', 'unknown_key', 'unavailable']) expect(signatureText(state)).not.toContain('_');
		for (const code of ['key_unexpected', 'key_additional', 'suite_missing', 'key_short', 'release_expired', 'old', 'other_system', 'no_packages', 'package_missing', 'replaces_system', 'replaces_gpu', 'redirect', 'similar_name', 'signature_weak']) {
			expect(analysisWarningText({ code, names: ['one', 'two'] })).toMatch(/\s/);
		}
		const other = packageRequestErrorText('something_new');
		for (const code of ['address_invalid', 'address_login', 'address_trusted', 'address_plain_http', 'address_refused', 'redirect_refused', 'not_for_system', 'ppa_not_found',
			'suite_invalid', 'content_invalid', 'index_differs', 'too_large', 'too_many_files', 'analysis_limit', 'analysis_required', 'repository_unusable', 'repository_exists',
			'not_checked', 'request_limit', 'request_exists', 'request_decided', 'booking_required', 'booking_ended', 'gpu_choice_required', 'repository_failed', 'repository_missing',
			'repository_unsigned', 'repository_conflict', 'pin_ambiguous', 'source_modified', 'source_unknown', 'plan_changed', 'request_other_packages', 'request_other_repository', 'request_decision_required', 'too_many_changes']) {
			expect(packageRequestErrorText(`gpu_resident_packages_${code}`), code).not.toBe(other);
		}
		expect(callErrorText(refusal('unreachable'), true)).toBe(t('error.unreachable'));
		expect(callErrorText(refusal('unreachable'))).toBe(tp('error.unreachable'));
		expect(callErrorText(new Error('x'))).toBe(tp('requestFailed'));
	});

	it('sends no repository when none is meant', () => {
		expect(placeBody({ address: '  ', suite: 'x', parts: [], key_url: '' })).toBeNull();
	});
});
