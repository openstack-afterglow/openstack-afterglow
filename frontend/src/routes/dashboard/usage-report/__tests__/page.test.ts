import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { get, writable } from 'svelte/store';
import { tick } from 'svelte';
import { siteConfig } from '$lib/config/site';
import { auth, type AuthState } from '$lib/stores/auth';
import { t as tp } from '$lib/i18n/ns/compute-pools';
import { t } from '$lib/i18n/ns/dashboard-home';
import { t as ta } from '$lib/i18n/ns/admin-ops';

const { mockGet, refreshCallbacks } = vi.hoisted(() => ({ mockGet: vi.fn(), refreshCallbacks: [] as Array<() => unknown> }));

vi.mock('$lib/api/client', () => ({ api: { get: mockGet, withExperience: () => ({ get: mockGet }) } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', projectId: 'project', projectName: 'Project One' }),
	authReady: writable(true),
	projectSwitching: writable(false),
	getAuthVerificationEpoch: () => 0,
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: (callback: () => unknown) => {
		refreshCallbacks.push(callback);
		return { active: false, intervalSeconds: 300, intervalOptions: [60, 300] };
	},
}));
vi.mock('$lib/stores/servicePermissions', () => ({
	observedProjectPermissions: writable({ loading: false, error: null, permissions: null }),
}));

import Page from '../+page.svelte';

const initialAuth: AuthState = {
	token: 'token', accessExpiresAt: null,
	userId: 'test-user', username: 'tester', projectId: 'project', projectName: 'Project One',
	availableProjects: [], roles: [], isSystemAdmin: false, federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false,
};
const trend = (overrides: Record<string, unknown> = {}) => ({
	current_pct: 28.1,
	slope_per_day: 0.57,
	projected_pct: 41.4,
	days_to_limit: null,
	trend_available: true,
	series: [30, 30, 32, 32, 34, 36, 36],
	...overrides,
});

function report(overrides: { quota?: Record<string, unknown>; forecast?: Record<string, unknown> } = {}) {
	return {
		range: '30d',
		start: '2026-08-27',
		end: '2026-09-26',
		stats: { instance_hours: 1440, vcpu_hours: 8640, ram_gb_hours: 51840, gpu_hours: 720, active_instances: 2, total_instances: 2 },
		flavor_hours: [
			{ flavor: 'cpu.4c_8g', instance_count: 1, usage_hours: 720, vcpus: 4, ram_mb: 8192, gpu_count: 0, vcpu_hours: 2880, gpu_hours: 0 },
			{ flavor: 'gpu.8c_64g_a10', instance_count: 1, usage_hours: 720, vcpus: 8, ram_mb: 65536, gpu_count: 1, vcpu_hours: 5760, gpu_hours: 720 },
		],
		instance_usage: [
			{
				instance_id: 'aaaaaaaa-1111-2222-3333-444444444444',
				name: 'train-01',
				flavor: 'gpu.8c_64g_a10',
				state: 'active',
				hours: 720,
				started_at: '2026-06-10T00:00:00+00:00',
				ended_at: null,
				vcpus: 8,
				memory_mb: 65536,
				gpu_count: 1,
			},
		],
		quota: {
			compute_available: true,
			storage_available: true,
			instances: { limit: 30, in_use: 8 },
			vcpus: { limit: 128, in_use: 36 },
			ram_mb: { limit: 262144, in_use: 86016 },
			volume_gb: { limit: 8000, in_use: 1250 },
			volumes: { limit: 60, in_use: 14 },
			gpu: [{ gpu_type: 'A10', in_use: 1, limit: 2 }],
			gpu_available: true,
			...overrides.quota,
		},
		forecast: {
			window_days: 7,
			horizon_days: 30,
			vcpus: trend({ days_to_limit: 12 }),
			ram_mb: trend({ current_pct: 32.8, slope_per_day: 1024, projected_pct: 44.5, series: [73728, 86016] }),
			volume_gb: trend({ current_pct: 15.6, slope_per_day: null, projected_pct: null, trend_available: false, series: [] }),
			gpu: { A10: trend({ current_pct: 50, slope_per_day: 0, projected_pct: 50, series: [1, 1, 1, 1, 1, 1, 1] }) },
			...overrides.forecast,
		},
	};
}

const QUOTAS = {
	compute: { instances: { limit: 30, in_use: 8 }, cores: { limit: 128, in_use: 36 }, ram: { limit: 262144, in_use: 86016 } },
	storage: { volumes: { limit: 60, in_use: 14 }, gigabytes: { limit: 8000, in_use: 1250 } },
	network: { floatingip: { limit: 16, in_use: 3 }, router: { limit: 10, in_use: 2 } },
	file_storage: { shares: { limit: 12, in_use: 4 }, gigabytes: { limit: 4096, in_use: 780 } },
	database: { instances_count: 0 },
	object_storage: { container_count: 0, object_count: 0, bytes_used: 0 },
	unavailable_sections: [],
	disabled_sections: [],
};

function mockSources(usageReport: unknown, quotas: Promise<unknown>) {
	mockGet.mockImplementation((path: string) => {
		if (path.startsWith('/api/v1/dashboard/usage-report')) return Promise.resolve(usageReport);
		if (path === '/api/v1/dashboard/quotas') return quotas;
		return Promise.reject(new Error('chat unavailable'));
	});
}

describe('usage report page', () => {
	const initialSiteConfig = get(siteConfig);

	beforeEach(() => {
		mockGet.mockReset();
		refreshCallbacks.length = 0;
		auth.set(initialAuth);
		siteConfig.update((config) => ({ ...config, services: { ...config.services, manila: true, swift: false, trove: false } }));
	});

	afterEach(() => {
		siteConfig.set(initialSiteConfig);
	});

	it('renders real flavors, GPU forecast rows and the project resource inventory', async () => {
		mockSources(report(), Promise.resolve(QUOTAS));

		const { container } = render(Page);

		expect((await screen.findAllByText('gpu.8c_64g_a10')).length).toBeGreaterThan(0);
		expect(screen.getByText('GPU ×1')).toBeTruthy();
		expect(screen.getByText('GPU A10')).toBeTruthy();
		expect(screen.getByText(/약 12일 후 한도 도달/)).toBeTruthy();
		expect(screen.getByText('쿼터 임박')).toBeTruthy();
		expect(screen.queryByText('unknown')).toBeNull();
		for (const title of ['flavors', 'forecast', 'instances', 'inventory'] as const) {
			expect(screen.getByRole('heading', { level: 2, name: t(`usageReport.${title}.title`) })).toBeTruthy();
		}
		expect(container.querySelectorAll('.responsive-table-embedded')).toHaveLength(2);

		const router = await screen.findByText('라우터');
		expect(router.parentElement?.textContent?.replace(/\s+/g, '')).toContain('2/10');
		expect(screen.getByText('공유')).toBeTruthy();
		// Absent optional quota keys are omitted rather than rendered as empty bars.
		expect(screen.queryByText('스냅샷')).toBeNull();
		expect(mockGet).toHaveBeenCalledWith('/api/v1/dashboard/quotas', 'token', 'project');
	});

	it('keeps all chat quantities in one unboxed definition list', async () => {
		const chat = { found: true, month_prompt_tokens: 120, month_completion_tokens: 35, month_credited_cost: 2, month_request_count: 7, quota_used: 9, quota_max: 100 };
		mockGet.mockImplementation((path: string) => Promise.resolve(
			path.startsWith('/api/v1/dashboard/usage-report') ? report() : path === '/api/v1/dashboard/quotas' ? QUOTAS : chat,
		));
		render(Page);
		const heading = await screen.findByRole('heading', { level: 2, name: t('usageReport.chat.title') });
		const card = heading.closest<HTMLElement>('.card')!;
		expect(card.querySelectorAll('dl > div')).toHaveLength(6);
		expect(card.querySelector('.stat-tile')).toBeNull();
		for (const [key, value] of [
			['monthTokens', '155'], ['inputTokens', '120'], ['outputTokens', '35'],
			['monthCredits', '2'], ['monthRequests', '7'],
			['monthQuota', t('usageReport.chat.quotaValue', { used: '9', max: '100' })],
		] as const) {
			expect(within(card).getByText(t(`usageReport.chat.${key}`)).nextElementSibling?.textContent).toBe(value);
		}
	});

	it('keeps the report visible when the resource inventory fails', async () => {
		mockSources(report(), Promise.reject(new Error('quota unavailable')));

		render(Page);

		expect(await screen.findByText('cpu.4c_8g')).toBeTruthy();
		expect(await screen.findByText(/프로젝트 리소스 현황을 불러오지 못했습니다/)).toBeTruthy();
	});

	it('labels unlimited quotas and resources without a trend', async () => {
		mockSources(
			report({ quota: { vcpus: { limit: -1, in_use: 36 } }, forecast: { vcpus: trend({ current_pct: null, projected_pct: null }) } }),
			Promise.resolve(QUOTAS),
		);

		render(Page);

		expect(await screen.findByText('무제한')).toBeTruthy();
		expect(screen.getByText('추세 데이터 없음')).toBeTruthy();
		expect(screen.queryByText('쿼터 임박')).toBeNull();
	});

	it('publishes the report while the optional inventory request is still pending', async () => {
		let resolveInventory!: (value: unknown) => void;
		const pendingInventory = new Promise((resolve) => { resolveInventory = resolve; });
		mockSources(report(), pendingInventory);

		render(Page);

		expect(await screen.findByText('cpu.4c_8g', {}, { timeout: 400 })).toBeTruthy();
		expect(screen.queryByText('라우터')).toBeNull();
		resolveInventory(QUOTAS);
		expect(await screen.findByText('라우터')).toBeTruthy();
	});

	it('publishes and refreshes quota and chat while the report is blocked', async () => {
		const pending = Promise.withResolvers<unknown>();
		const chat = { found: true, month_prompt_tokens: 123456789, month_completion_tokens: 0, month_credited_cost: 0, month_request_count: 1, quota_used: 1, quota_max: 10 };
		let reads = 0;
		mockGet.mockImplementation((path: string) => {
			if (path.startsWith('/api/v1/dashboard/usage-report')) return pending.promise;
			if (path === '/api/v1/dashboard/quotas') {
				return Promise.resolve({ ...QUOTAS, network: { router: { limit: 10, in_use: ++reads } } });
			}
			return Promise.resolve(chat);
		});
		render(Page);
		const router = await screen.findByText('라우터');
		await screen.findAllByText('123,456,789');
		expect(screen.queryByText('cpu.4c_8g')).toBeNull();
		void refreshCallbacks.at(-1)?.();
		await vi.waitFor(() => expect(router.parentElement?.textContent?.replace(/\s+/g, '')).toContain('2/10'));
		expect(mockGet.mock.calls.filter(([path]) => path.startsWith('/api/v1/dashboard/usage-report'))).toHaveLength(1);
		pending.resolve(report());
		await screen.findByText('cpu.4c_8g');
	});

	it('keeps the settled report and its day count when the requested range fails', async () => {
		mockSources(report(), Promise.resolve(QUOTAS));
		render(Page);
		const flavor = await screen.findByText('cpu.4c_8g');
		const pending = Promise.withResolvers<unknown>();
		mockGet.mockImplementation((path: string) => path.endsWith('range=7d') ? pending.promise : Promise.resolve(QUOTAS));
		await fireEvent.click(screen.getByRole('button', { name: t('usageReport.period', { days: 7 }) }));
		expect(screen.getByText('48')).toBeTruthy();
		pending.reject(new Error('report unavailable'));
		await screen.findByText(/report unavailable/);
		expect(screen.getByText('cpu.4c_8g')).toBe(flavor);
		expect(screen.getByText('48')).toBeTruthy();
	});

	it('keeps the resource inventory mounted through an auto-refresh and publishes the new totals', async () => {
		mockSources(report(), Promise.resolve(QUOTAS));
		render(Page);
		const router = await screen.findByText('라우터');
		expect(router.parentElement?.textContent?.replace(/\s+/g, '')).toContain('2/10');

		const nextInventory = Promise.withResolvers<unknown>();
		mockSources(report(), nextInventory.promise);
		void refreshCallbacks.at(-1)?.();
		await tick();
		// A background refresh must not swap the inventory for a skeleton (which would remount and regrow every bar).
		expect(screen.getByText('라우터')).toBe(router);

		nextInventory.resolve({ ...QUOTAS, network: { ...QUOTAS.network, router: { limit: 10, in_use: 3 } } });
		await vi.waitFor(() => expect(router.parentElement?.textContent?.replace(/\s+/g, '')).toContain('3/10'));
		expect(screen.getByText('라우터')).toBe(router);
	});

	it('does not present normalized zero inventory for services whose strict quota failed', async () => {
		mockSources(
			report({ quota: { compute_available: false, storage_available: false } }),
			Promise.resolve({
				...QUOTAS,
				compute: { instances: { limit: -1, in_use: 0 }, key_pairs: { limit: -1, in_use: 0 } },
				storage: { volumes: { limit: -1, in_use: 0 } },
			}),
		);

		render(Page);

		expect(await screen.findByText('라우터')).toBeTruthy();
		expect(screen.getByText('컴퓨트 쿼터를 불러오지 못했습니다')).toBeTruthy();
		expect(screen.getByText('블록 스토리지 쿼터를 불러오지 못했습니다')).toBeTruthy();
		expect(screen.queryByText('컴퓨트 한도')).toBeNull();
		expect(screen.queryByRole('region', { name: '블록 스토리지' })).toBeNull();
		expect(screen.queryByText('키페어 한도 (사용자별)')).toBeNull();
	});

	it.each([[false, false], [true, false], [false, true], [true, true]])(
		'keeps Trove failure=%s and Swift failure=%s independent from native zero',
		async (databaseFailed, objectStorageFailed) => {
			siteConfig.update((config) => ({ ...config, services: { ...config.services, swift: true, trove: true } }));
			mockSources(report(), Promise.resolve({
				...QUOTAS,
				database: { instances_count: databaseFailed ? null : 0 },
				object_storage: objectStorageFailed ? null : QUOTAS.object_storage,
				unavailable_sections: [
					...(databaseFailed ? ['database'] : []),
					...(objectStorageFailed ? ['object_storage'] : []),
				],
			}));
			render(Page);
			expect(await screen.findByText('라우터')).toBeTruthy();
			expect(screen.getByText('cpu.4c_8g')).toBeTruthy();
			const database = within(screen.getByRole('region', { name: t('usageReport.resources.database') }));
			const objects = within(screen.getByRole('region', { name: t('usageReport.resources.objectStorage') }));
			const databaseRegion = screen.getByRole('region', { name: t('usageReport.resources.database') });
			expect(databaseRegion.querySelector('dl')).toBeTruthy();
			expect(databaseRegion.querySelector('.stat-tile, .rounded-lg')).toBeNull();
			if (databaseFailed) {
				expect(database.getByText(ta('overview.availability.unknown'))).toBeTruthy();
				expect(database.queryByText('0')).toBeNull();
			} else {
				expect(database.getByText('0')).toBeTruthy();
				expect(database.queryByText(ta('overview.availability.unknown'))).toBeNull();
			}
			if (objectStorageFailed) {
				expect(objects.getByText(ta('overview.availability.unknown'))).toBeTruthy();
				expect(objects.queryByText('0')).toBeNull();
				expect(objects.queryByText('0 B')).toBeNull();
			} else {
				expect(objects.getAllByText('0')).toHaveLength(2);
				expect(objects.getByText('0 B')).toBeTruthy();
				expect(objects.queryByText(ta('overview.availability.unknown'))).toBeNull();
			}
			expect(screen.queryByText(t('usageReport.inventory.loadFailed'))).toBeNull();
		},
	);

	it('keeps explicitly disabled optional services distinct from native failure', async () => {
		siteConfig.update((config) => ({ ...config, services: { ...config.services, swift: true, trove: true } }));
		mockSources(report(), Promise.resolve({
			...QUOTAS,
			database: { instances_count: null },
			object_storage: null,
			disabled_sections: ['database', 'object_storage'],
		}));
		render(Page);
		expect(await screen.findByText('라우터')).toBeTruthy();
		expect(screen.getAllByText(ta('overview.availability.disabled'))).toHaveLength(2);
		expect(screen.queryByText(ta('overview.availability.unknown'))).toBeNull();
	});

	it('calculates the RAM quota bar using sub-GB allocations', async () => {
		mockSources(
			report({ quota: { ram_mb: { limit: 512, in_use: 256 } }, forecast: { ram_mb: trend({ current_pct: 50 }) } }),
			Promise.resolve(QUOTAS),
		);

		render(Page);

		const ramBar = (await screen.findByText('RAM')).closest('.usage-bar');
		expect(ramBar?.textContent?.replace(/\s+/g, '')).toContain('0.25GB/0.5GB50%');
	});

	it('ignores late report and chat usage from another project', async () => {
		let resolveOldReport!: (value: unknown) => void;
		let resolveOldChat!: (value: unknown) => void;
		const oldReport = new Promise((resolve) => { resolveOldReport = resolve; });
		const oldChat = new Promise((resolve) => { resolveOldChat = resolve; });
		mockGet.mockImplementation((path: string, _token: string, project: string) => {
			if (path.startsWith('/api/v1/dashboard/usage-report')) return project === 'project' ? oldReport : Promise.resolve(report());
			if (path === '/api/v1/dashboard/quotas') return Promise.resolve(QUOTAS);
			if (path === '/api/v1/chat/usage') return project === 'project' ? oldChat : Promise.reject(new Error('unavailable'));
			return Promise.reject(new Error('unexpected path'));
		});

		render(Page);
		await tick();
		expect(mockGet).toHaveBeenCalledWith('/api/v1/chat/usage', 'token', 'project');
		auth.set({ ...initialAuth, token: 'token-2', projectId: 'project-2', projectName: 'Project Two' });
		expect(await screen.findByText('cpu.4c_8g')).toBeTruthy();
		resolveOldReport({ ...report(), flavor_hours: [{ ...report().flavor_hours[0], flavor: 'old-project-flavor' }] });
		resolveOldChat({ found: true, month_prompt_tokens: 123456789, month_completion_tokens: 0, month_credited_cost: 0, month_request_count: 1, quota_used: 1, quota_max: 10 });
		await oldReport;
		await oldChat;
		await tick();
		expect(screen.queryByText('old-project-flavor')).toBeNull();
		expect(screen.queryAllByText('123,456,789')).toHaveLength(0);
	});

	it.each(['userId', 'sessionId', 'identityDomainId', 'domainId'] as const)('clears report, inventory and chat on same-project %s replacement without clearing them on renewal', async field => {
		const chat = { found: true, month_prompt_tokens: 123456789, month_completion_tokens: 0, month_credited_cost: 0, month_request_count: 1, quota_used: 1, quota_max: 10 };
		mockGet.mockImplementation((path: string) => Promise.resolve(
			path.startsWith('/api/v1/dashboard/usage-report') ? report() : path === '/api/v1/dashboard/quotas' ? QUOTAS : chat,
		));
		render(Page);
		const oldRouter = await screen.findByText('라우터');
		await screen.findAllByText('123,456,789');
		await screen.findByText('cpu.4c_8g');

		const oldReport = Promise.withResolvers<unknown>();
		const oldInventory = Promise.withResolvers<unknown>();
		const oldChat = Promise.withResolvers<unknown>();
		mockGet.mockImplementation((path: string) => path.startsWith('/api/v1/dashboard/usage-report') ? oldReport.promise : path === '/api/v1/dashboard/quotas' ? oldInventory.promise : oldChat.promise);
		auth.set({ ...initialAuth, token: 'renewed-token' });
		await tick();
		expect(screen.getByText('라우터')).toBe(oldRouter);
		expect(screen.getByText('cpu.4c_8g')).toBeTruthy();
		expect(screen.getAllByText('123,456,789').length).toBeGreaterThan(0);
		expect(mockGet).toHaveBeenCalledWith('/api/v1/dashboard/usage-report?range=30d', 'renewed-token', 'project');

		const nextReport = Promise.withResolvers<unknown>();
		const nextInventory = Promise.withResolvers<unknown>();
		const nextChat = Promise.withResolvers<unknown>();
		mockGet.mockImplementation((path: string) => path.startsWith('/api/v1/dashboard/usage-report') ? nextReport.promise : path === '/api/v1/dashboard/quotas' ? nextInventory.promise : nextChat.promise);
		auth.set({ ...initialAuth, token: 'renewed-token', [field]: 'replacement-owner' });
		await tick();
		expect(screen.queryByText('cpu.4c_8g')).toBeNull();
		expect(screen.queryByText('라우터')).toBeNull();
		expect(screen.queryAllByText('123,456,789')).toHaveLength(0);

		oldReport.resolve({ ...report(), flavor_hours: [{ ...report().flavor_hours[0], flavor: 'stale-owner-flavor' }] });
		oldInventory.resolve(QUOTAS);
		oldChat.resolve(chat);
		await Promise.all([oldReport.promise, oldInventory.promise, oldChat.promise]);
		await tick();
		expect(screen.queryByText('stale-owner-flavor')).toBeNull();
		expect(screen.queryByText('라우터')).toBeNull();
		expect(screen.queryAllByText('123,456,789')).toHaveLength(0);

		nextReport.resolve({ ...report(), flavor_hours: [{ ...report().flavor_hours[0], flavor: 'replacement-owner-flavor' }] });
		await screen.findByText('replacement-owner-flavor');
		expect(screen.queryByText('라우터')).toBeNull();
		expect(screen.queryAllByText('123,456,789')).toHaveLength(0);
		nextInventory.resolve({ ...QUOTAS, network: { ...QUOTAS.network, router: { limit: 10, in_use: 6 } } });
		nextChat.resolve({ ...chat, month_prompt_tokens: 987654321 });
		const newRouter = await screen.findByText('라우터');
		expect(newRouter.parentElement?.textContent?.replace(/\s+/g, '')).toContain('6/10');
		await screen.findAllByText('987,654,321');
	});

	it('labels shared domain consumption and explicit cap-limited remaining without project-derived forecasts', async () => {
		mockSources(report({ quota: {
			vcpus: { limit: 100, in_use: 60, available: 2, quota_scope: 'domain', domain_id: 'domain-a', project_limit: 8, project_in_use: 6 },
			ram_mb: { limit: 262144, in_use: 131072, available: 1024, quota_scope: 'domain', domain_id: 'domain-a' },
			gpu: [{ gpu_type: 'CUSTOM_PCI_10DE_2236', limit: 4, in_use: 2, available: 0, quota_scope: 'domain', domain_id: 'domain-a', project_limit: 1, project_in_use: 1 }],
		} }), Promise.resolve(QUOTAS));
		render(Page);
		expect((await screen.findAllByText(tp('domainQuotaTitle'))).length).toBe(3);
		expect(screen.getAllByText(t('usageReport.forecast.noTrend')).length).toBeGreaterThanOrEqual(3);
		expect(screen.getByText('GPU CUSTOM_PCI_10DE_2236')).toBeTruthy();
		expect(screen.getAllByText(`${tp('projectCaps')}:`)).toHaveLength(2);
	});

	it('keeps paused pool state distinct from zero usage and retains independent storage', async () => {
		mockSources(report({ quota: { compute_available: false, gpu_available: false, vcpus: null, ram_mb: null, gpu: [], compute_pool: { state: 'paused', domain_id: 'domain-a', limits: {}, usage: {}, available: {}, project_limits: {}, project_usage: {}, project_available: {} } } }), Promise.resolve(QUOTAS));
		render(Page);
		expect(await screen.findByText(tp('pauseHelp'))).toBeTruthy();
		expect(screen.getByText(t('usageReport.forecast.computeFailed'))).toBeTruthy();
		expect(screen.getByText(t('usageReport.resources.volumeCount'))).toBeTruthy();
	});
});
