import { fireEvent, render, screen } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';
import { auth, authReady } from '../auth';
import { DEFAULT_BETA_FEATURES, betaFeatures } from '../betaFeatures';
import { resetWizard, wizard } from '../wizard';
import { siteConfig } from '$lib/config/site';
import { api } from '$lib/api/client';
import { t } from '$lib/i18n/ns/vm-wizard';
import { get } from 'svelte/store';
import { toast } from '../toast';
import { goto } from '$app/navigation';
import { captureFlowExperience } from './experienceFlowHarness';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/environment', () => ({ browser: true }));
vi.mock('$lib/mockup/transport', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/mockup/transport')>();
	return { ...actual, maybeMockInstanceCreateStream: () => null };
});

import VmCreateStoreLoadWrapper from './_VmCreateStoreLoadWrapper.svelte';

function deferred<T>() {
	let resolve!: (value: T) => void;
	let reject!: (reason?: unknown) => void;
	const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
	return { promise, resolve, reject };
}

function jsonResponse(value: unknown): Response {
	return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } });
}

// Submit trusts a capacity snapshot read within the last 20 s; tests of the submit-time read age it first.
let clock: MockInstance<() => number> | undefined;
function ageSnapshot(ms = 60_000) {
	clock?.mockRestore();
	clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + ms);
}

describe('VM create real API-client scope races', () => {
	beforeEach(() => {
		vi.restoreAllMocks();
		vi.mocked(goto).mockClear();
		api.clearPrefetchCache();
		resetWizard();
		betaFeatures.set(DEFAULT_BETA_FEATURES);
		auth.set({ token: 'same-token', refreshToken: null, accessExpiresAt: null, userId: 'user', username: 'user', projectId: 'project-a', projectName: 'Project A', availableProjects: [], roles: [], isSystemAdmin: false, federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false });
		auth.update(value => ({ ...value, canWrite: true }));
		authReady.set(true);
		siteConfig.update(config => ({ ...config, runtime: { ...config.runtime, api_base: 'https://afterglow.test' }, services: { ...config.services, manila: false } }));
	});

	it.each([false, true])('does not use a warm catalog for create capacity or request server refresh except manually (admin=%s)', async (adminMode) => {
		if (adminMode) { auth.update(value => ({ ...value, isSystemAdmin: true })); authReady.set(true); }
		const targetProjectId = 'project/a?x=1';
		const catalogPath = adminMode
			? `/api/v1/admin/instances/flavors-for-project?project_id=${encodeURIComponent(targetProjectId)}`
			: '/api/v1/flavors';
		const capacityRequests: URL[] = [];
		const catalog = [{ id: 'catalog', name: 'warm-catalog', vcpus: 1, ram: 1024, disk: 20 }];
		const createFlavor = {
			id: 'create', name: 'create-capacity', vcpus: 1, ram: 1024, disk: 20,
			eligibility: {
				selectable: true, blockers: [],
				requirements: { instances: 1, cores: 1, ram_mb: 1024, gpus: {} },
				remaining: { instances: 5, cores: 8, ram_mb: 8192, gpus: {} },
				capacity: {
					status: 'available', checked_at: '2026-10-01T00:00:00+00:00', candidate_hosts: 1,
					cpu_resource_class: 'VCPU', remaining_vcpus: 8, remaining_ram_mb: 8192,
				},
			},
		};
		const createRequests: string[] = [];
		const pendingCreate = deferred<Response>();
		const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/instances/async' || url.pathname === '/api/v1/admin/instances/async') {
				createRequests.push(url.pathname);
				return pendingCreate.promise;
			}
			if (url.pathname === '/api/v1/flavors' || url.pathname === '/api/v1/admin/instances/flavors-for-project') {
				if (url.searchParams.get('capacity') !== 'create') return Promise.resolve(jsonResponse(catalog));
				capacityRequests.push(url);
				expect(new Headers(init?.headers).get('X-Project-Id')).toBe('project-a');
				return Promise.resolve(jsonResponse([createFlavor]));
			}
			return Promise.resolve(jsonResponse([]));
		});
		vi.stubGlobal('fetch', fetch);
		await api.prefetch(catalogPath, 'same-token', 'project-a');
		const dispatched = fetch.mock.calls.length;
		expect(await api.get(catalogPath, 'same-token', 'project-a')).toEqual(catalog);
		expect(fetch.mock.calls).toHaveLength(dispatched);
		if (adminMode) wizard.update(state => ({ ...state, targetProjectId }));
		render(VmCreateStoreLoadWrapper, { adminMode });
		await fireEvent.click(screen.getByTestId('init'));
		await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('create-capacity'));
		await fireEvent.click(screen.getByTestId('select-first-flavor'));
		await fireEvent.click(screen.getByTestId('refresh-periodic'));
		await vi.waitFor(() => expect(screen.getByTestId('background-refreshing').textContent).toBe('idle'));
		await fireEvent.click(screen.getByTestId('refresh-manual'));
		await vi.waitFor(() => expect(screen.getByTestId('refreshing').textContent).toBe('idle'));
		await fireEvent.click(screen.getByTestId('step-six'));
		ageSnapshot();
		await fireEvent.click(screen.getByTestId('deploy'));
		await vi.waitFor(() => expect(createRequests).toEqual([adminMode ? '/api/v1/admin/instances/async' : '/api/v1/instances/async']));
		expect(capacityRequests.map(url => url.searchParams.get('refresh'))).toEqual([null, null, 'true', null]);
		if (adminMode) expect(capacityRequests.every(url => url.searchParams.get('project_id') === targetProjectId)).toBe(true);
		await fireEvent.click(screen.getByTestId('destroy'));
		pendingCreate.reject(new DOMException('aborted', 'AbortError'));
	});

	it('cancels the obsolete A request and accepts a fresh A request after A to B to A', async () => {
		const firstA = deferred<Response>();
		const secondA = deferred<Response>();
		let aFlavorCalls = 0;
		vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
			const url = new URL(String(input));
			const projectId = new Headers(init?.headers).get('X-Project-Id');
			const signal = init?.signal;
			if (url.pathname === '/api/v1/flavors' && projectId === 'project-a') {
				aFlavorCalls += 1;
				const pending = aFlavorCalls === 1 ? firstA : secondA;
				signal?.addEventListener('abort', () => pending.reject(new DOMException('aborted', 'AbortError')), { once: true });
				return pending.promise;
			}
			if (url.pathname === '/api/v1/flavors' && projectId === 'project-b') {
				return Promise.resolve(jsonResponse([{ id: 'flavor-b', name: 'project-b-flavor', vcpus: 1, ram: 1024, disk: 20 }]));
			}
			if (url.pathname === '/api/v1/dashboard/quotas') {
				return Promise.resolve(jsonResponse({
					compute: { cores: { limit: 100, in_use: 60 } },
					native_compute: { cores: { limit: projectId === 'project-b' ? 8 : -1, in_use: projectId === 'project-b' ? 3 : 2 } },
				}));
			}
			return Promise.resolve(jsonResponse([]));
		}));

		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await vi.waitFor(() => expect(aFlavorCalls).toBe(1));
		auth.update(state => ({ ...state, projectId: 'project-b', projectName: 'Project B' }));
		await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('project-b-flavor'));
		await vi.waitFor(() => expect(screen.getByTestId('quota').textContent).toBe('8'));
		auth.update(state => ({ ...state, projectId: 'project-a', projectName: 'Project A' }));
		await vi.waitFor(() => expect(aFlavorCalls).toBe(2));
		secondA.resolve(jsonResponse([{ id: 'flavor-a-new', name: 'project-a-new-flavor', vcpus: 2, ram: 2048, disk: 20 }]));
		await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('project-a-new-flavor'));
		firstA.resolve(jsonResponse([{ id: 'flavor-a-old', name: 'obsolete-project-a-flavor', vcpus: 1, ram: 1024, disk: 20 }]));
		await Promise.resolve(); await Promise.resolve();
		expect(screen.getByTestId('flavor').textContent).toBe('project-a-new-flavor');
		expect(JSON.parse(screen.getByTestId('quota-summary').textContent!)).toEqual({ cores: { limit: -1, in_use: 2 } });
	});

	it('re-reads configuration options retired by a same-scope mutation instead of loading forever', async () => {
		const pendingNetworks: Array<{ promise: Promise<Response>; resolve: (value: Response) => void }> = [];
		vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/networks') {
				const pending = deferred<Response>();
				pendingNetworks.push(pending);
				return pending.promise;
			}
			if (url.pathname === '/api/v1/networks/default') return Promise.resolve(jsonResponse({ network_id: null }));
			if (url.pathname === '/api/v1/dashboard/quotas') return Promise.resolve(jsonResponse({}));
			if (url.pathname === '/api/v1/flavors/compositions') return Promise.resolve(jsonResponse({}));
			return Promise.resolve(jsonResponse([]));
		}));
		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await vi.waitFor(() => expect(pendingNetworks).toHaveLength(1));
		// A composer save, GitHub lookup or cloud-init save retires every same-scope shared read.
		await api.post('/api/v1/flavors/compositions', {}, 'same-token', 'project-a');
		pendingNetworks[0].resolve(jsonResponse([{ id: 'stale', name: 'Stale' }]));
		await fireEvent.click(screen.getByTestId('step-five'));
		await vi.waitFor(() => expect(pendingNetworks).toHaveLength(2));
		pendingNetworks[1].resolve(jsonResponse([{ id: 'net-1', name: 'Default' }]));
		await vi.waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('ready'));
		expect(screen.getByTestId('network').textContent).toBe('Default');
		expect(screen.queryByRole('alert')).toBeNull();
	});

	it('stops re-reading after bounded retirements and surfaces a retryable error', async () => {
		const pendingNetworks: Array<{ promise: Promise<Response>; resolve: (value: Response) => void }> = [];
		vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/networks') {
				const pending = deferred<Response>();
				pendingNetworks.push(pending);
				return pending.promise;
			}
			if (url.pathname === '/api/v1/networks/default') return Promise.resolve(jsonResponse({ network_id: null }));
			if (url.pathname === '/api/v1/dashboard/quotas') return Promise.resolve(jsonResponse({}));
			if (url.pathname === '/api/v1/flavors/compositions') return Promise.resolve(jsonResponse({}));
			return Promise.resolve(jsonResponse([]));
		}));
		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await fireEvent.click(screen.getByTestId('step-five'));
		// Every attempt is retired by a same-scope mutation: 1 initial read + 2 bounded retries.
		for (let attempt = 1; attempt <= 3; attempt += 1) {
			await vi.waitFor(() => expect(pendingNetworks).toHaveLength(attempt));
			await api.post('/api/v1/flavors/compositions', {}, 'same-token', 'project-a');
			pendingNetworks[attempt - 1].resolve(jsonResponse([{ id: 'stale', name: 'Stale' }]));
		}
		await vi.waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
		expect(pendingNetworks).toHaveLength(3);
		expect(JSON.parse(screen.getByTestId('step-errors').textContent!)).toEqual([
			{ key: 'networks', label: t('options.item.networks'), message: t('options.cancelled') },
		]);
		// The explicit retry starts a fresh bounded cycle and can succeed.
		await fireEvent.click(screen.getByTestId('retry'));
		await vi.waitFor(() => expect(pendingNetworks).toHaveLength(4));
		pendingNetworks[3].resolve(jsonResponse([{ id: 'net-1', name: 'Default' }]));
		await vi.waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('ready'));
		expect(screen.queryByRole('alert')).toBeNull();
	});

	it.each([
		[new TypeError('Failed to fetch'), 'options.network' as const],
		[new DOMException('signal timed out', 'TimeoutError'), 'options.timeout' as const],
	])('names the failed lookup and its browser-side failure class (%s)', async (failure, messageKey) => {
		vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/keypairs') return Promise.reject(failure);
			if (url.pathname === '/api/v1/networks') return Promise.resolve(jsonResponse([{ id: 'net-1', name: 'Default' }]));
			if (url.pathname === '/api/v1/networks/default') return Promise.resolve(jsonResponse({ network_id: null }));
			if (url.pathname === '/api/v1/dashboard/quotas') return Promise.resolve(jsonResponse({}));
			return Promise.resolve(jsonResponse([]));
		}));
		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await fireEvent.click(screen.getByTestId('step-five'));
		await vi.waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
		expect(JSON.parse(screen.getByTestId('step-errors').textContent!)).toEqual([
			{ key: 'keypairs', label: t('options.item.keypairs'), message: t(messageKey) },
		]);
	});

	it('reports an HTTP failure with its status', async () => {
		vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/networks/default') return Promise.resolve(new Response('{"detail":"x"}', { status: 503, headers: { 'Content-Type': 'application/json' } }));
			if (url.pathname === '/api/v1/dashboard/quotas') return Promise.resolve(jsonResponse({}));
			return Promise.resolve(jsonResponse([]));
		}));
		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await fireEvent.click(screen.getByTestId('step-five'));
		await vi.waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
		expect(JSON.parse(screen.getByTestId('step-errors').textContent!)).toEqual([
			{ key: 'defaultNetwork', label: t('options.item.defaultNetwork'), message: t('options.loadFailed', { status: 503 }) },
		]);
	});

	it('links the shared capacity read to the create action, awaits admission, and observes actual SSE state without content', async () => {
		const createFlavor = {
			id: 'source-flavor', name: 'source-flavor', vcpus: 1, ram: 1024, disk: 20,
			eligibility: {
				selectable: true, blockers: [],
				requirements: { instances: 1, cores: 1, ram_mb: 1024, gpus: {} },
				remaining: { instances: 5, cores: 8, ram_mb: 8192, gpus: {} },
				capacity: { status: 'available', checked_at: '2026-10-01T00:00:00Z', candidate_hosts: 1, cpu_resource_class: 'VCPU', remaining_vcpus: 8, remaining_ram_mb: 8192 },
			},
		};
		const requests: { path: string; headers: Headers }[] = [];
		const capacity = Promise.withResolvers<Response>();
		let stream!: ReadableStreamDefaultController<Uint8Array>;
		let holdCapacity = false;
		const transport: typeof fetch = async (input, init) => {
			const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, 'https://afterglow.test');
			const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
			requests.push({ path: `${url.pathname}${url.search}`, headers });
			if (url.pathname === '/api/v1/flavors') {
				if (holdCapacity) return capacity.promise;
				return jsonResponse([createFlavor]);
			}
			if (url.pathname === '/api/v1/instances/async') return new Response(new ReadableStream<Uint8Array>({
				start(controller) { stream = controller; },
			}), { headers: { 'Content-Type': 'text/event-stream', 'X-Request-Id': `req-${'a'.repeat(32)}` } });
			return jsonResponse(url.pathname === '/api/v1/dashboard/quotas' ? {} : []);
		};
		const captured = captureFlowExperience('/dashboard/compute/instances', () => get(auth), transport);
		try {
			render(VmCreateStoreLoadWrapper);
			await fireEvent.click(screen.getByTestId('init'));
			await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('source-flavor'));
			await fireEvent.click(screen.getByTestId('select-first-flavor'));
			await fireEvent.click(screen.getByTestId('step-six'));
			const beforeSubmit = requests.length;
			holdCapacity = true;
			ageSnapshot();
			await fireEvent.click(screen.getByTestId('deploy'));
			await vi.waitFor(() => expect(requests.slice(beforeSubmit).some(request => request.path.includes('capacity=create'))).toBe(true));
			expect(requests.some(request => request.path === '/api/v1/instances/async')).toBe(false);
			capacity.resolve(jsonResponse([createFlavor]));
			await vi.waitFor(() => expect(requests.some(request => request.path === '/api/v1/instances/async')).toBe(true));
			const checked = requests.slice(beforeSubmit).find(request => request.path.includes('capacity=create'))!;
			const post = requests.find(request => request.path === '/api/v1/instances/async')!;
			const actionId = post.headers.get('X-Afterglow-Experience-Action');
			expect(actionId).toMatch(/^[a-f0-9-]{36}$/);
			expect(checked.headers.has('X-Afterglow-Experience-Action')).toBe(false);
			expect(post.headers.get('X-Afterglow-Experience-Segment')).toBe(checked.headers.get('X-Afterglow-Experience-Segment'));
			expect(post.headers.get('X-Afterglow-Experience-Span')).not.toBe(checked.headers.get('X-Afterglow-Experience-Span'));
			const encoder = new TextEncoder();
			stream.enqueue(encoder.encode('data: {"step":"server_creating","progress":70,"message":"private-progress-message"}\n\n'));
			await vi.waitFor(() => expect(screen.getByTestId('deploy-step').textContent).toBe('server_creating'));
			stream.enqueue(encoder.encode('data: {"step":"completed","progress":100,"message":"private-completion-message"}\n\n'));
			await vi.waitFor(() => expect(goto).toHaveBeenCalledWith('/dashboard/compute/instances'));
			const events = await captured.flush();
			const linked = events.filter(event => event.action_id === actionId);
			expect(linked.some(event => event.event_type === 'result.received' && event.payload.physical_span_id === checked.headers.get('X-Afterglow-Experience-Span'))).toBe(true);
			expect(linked.some(event => event.event_type === 'result.received' && event.payload.http_status === 200)).toBe(true);
			expect(linked.some(event => event.event_type === 'result.received' && event.payload.stage === 'state')).toBe(true);
			expect(linked.some(event => event.event_type === 'result.committed')).toBe(true);
			expect(JSON.stringify(events)).not.toContain('private-progress-message');
			expect(JSON.stringify(events)).not.toContain('private-completion-message');
			stream.close();
		} finally {
			captured.collector.destroy();
			vi.restoreAllMocks();
		}
	});

	it.each([
		['failed', 'warning', 'toast.usageRequestFailed'],
		['submitted', 'info', 'toast.usageRequestSubmitted'],
	] as const)('tells the user when the long-period approval request was %s after creation', async (outcome, type, key) => {
		const createFlavor = {
			id: 'source-flavor', name: 'source-flavor', vcpus: 1, ram: 1024, disk: 20,
			eligibility: {
				selectable: true, blockers: [],
				requirements: { instances: 1, cores: 1, ram_mb: 1024, gpus: {} },
				remaining: { instances: 5, cores: 8, ram_mb: 8192, gpus: {} },
				capacity: { status: 'available', checked_at: '2026-10-01T00:00:00Z', candidate_hosts: 1, cpu_resource_class: 'VCPU', remaining_vcpus: 8, remaining_ram_mb: 8192 },
			},
		};
		const completed = { step: 'completed', progress: 100, message: 'done', instance_id: 'vm-1', usage_request: outcome };
		vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input));
			if (url.pathname === '/api/v1/flavors') return jsonResponse([createFlavor]);
			if (url.pathname === '/api/v1/instances/async') {
				return new Response(`data: ${JSON.stringify(completed)}\n\n`, { headers: { 'Content-Type': 'text/event-stream' } });
			}
			return jsonResponse(url.pathname === '/api/v1/dashboard/quotas' ? {} : []);
		}));
		for (const item of get(toast)) toast.remove(item.id);
		render(VmCreateStoreLoadWrapper);
		await fireEvent.click(screen.getByTestId('init'));
		await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('source-flavor'));
		await fireEvent.click(screen.getByTestId('select-first-flavor'));
		await fireEvent.click(screen.getByTestId('step-six'));
		await fireEvent.click(screen.getByTestId('deploy'));
		await vi.waitFor(() => expect(get(toast).some(item => item.message === t(key))).toBe(true));
		const notice = get(toast).find(item => item.message === t(key))!;
		expect(notice.type).toBe(type);
		if (outcome === 'failed') {
			// Stays until dismissed and reopens the extension dialog for that instance.
			expect(notice.duration).toBe(0);
			vi.mocked(goto).mockClear();
			notice.action!.onClick();
			expect(goto).toHaveBeenCalledWith('/dashboard/compute/instances/vm-1#usage-schedule');
		} else {
			expect(notice.action).toBeUndefined();
		}
	});

	it('links server-rejected submission to validation without retrying or recording rejected input', async () => {
		const createFlavor = {
			id: 'validated-flavor', name: 'validated-flavor', vcpus: 1, ram: 1024, disk: 20,
			eligibility: {
				selectable: true, blockers: [],
				requirements: { instances: 1, cores: 1, ram_mb: 1024, gpus: {} },
				remaining: { instances: 5, cores: 8, ram_mb: 8192, gpus: {} },
				capacity: { status: 'available', checked_at: '2026-10-01T00:00:00Z', candidate_hosts: 1, cpu_resource_class: 'VCPU', remaining_vcpus: 8, remaining_ram_mb: 8192 },
			},
		};
		const rejectedInput = 'PRIVATE-VM-VALIDATION-INPUT';
		const submissions: Headers[] = [];
		const transport: typeof fetch = async (input, init) => {
			const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, 'https://afterglow.test');
			if (url.pathname === '/api/v1/flavors') return jsonResponse([createFlavor]);
			if (url.pathname === '/api/v1/instances/async') {
				submissions.push(new Headers(init?.headers));
				return new Response(JSON.stringify({ detail: [{ type: 'less_than_equal', loc: ['body', 'root_volume_size'], input: rejectedInput }] }), {
					status: 422, headers: { 'Content-Type': 'application/json', 'X-Request-Id': `req-${'b'.repeat(32)}` },
				});
			}
			return jsonResponse(url.pathname === '/api/v1/dashboard/quotas' ? {} : []);
		};
		const captured = captureFlowExperience('/dashboard/compute/instances', () => get(auth), transport);
		try {
			render(VmCreateStoreLoadWrapper);
			await fireEvent.click(screen.getByTestId('init'));
			await vi.waitFor(() => expect(screen.getByTestId('flavor').textContent).toBe('validated-flavor'));
			await fireEvent.click(screen.getByTestId('select-first-flavor'));
			await fireEvent.click(screen.getByTestId('step-six'));
			await fireEvent.click(screen.getByTestId('deploy'));
			await vi.waitFor(() => expect(submissions).toHaveLength(1));
			await vi.waitFor(() => expect(screen.getByTestId('deploying').textContent).toBe('idle'));
			const actionId = submissions[0].get('X-Afterglow-Experience-Action');
			expect(actionId).toMatch(/^[a-f0-9-]{36}$/);
			const events = await captured.flush();
			expect(submissions).toHaveLength(1);
			const linked = events.filter(event => event.action_id === actionId);
			expect(linked.some(event => event.event_type === 'validation.rejected' && event.payload.reason === 'policy')).toBe(true);
			expect(linked.some(event => event.event_type === 'view.state_changed' && event.payload.state === 'error')).toBe(true);
			expect(linked.some(event => event.event_type === 'view.state_changed' && event.payload.state === 'ready')).toBe(false);
			expect(JSON.stringify(events)).not.toContain(rejectedInput);
			expect(goto).not.toHaveBeenCalled();
		} finally {
			captured.collector.destroy();
			vi.restoreAllMocks();
		}
	});
});
