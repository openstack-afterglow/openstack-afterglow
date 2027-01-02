<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { createCoalescedRefresh, type CoalescedRefresh } from '$lib/utils/coalescedRefresh';
	import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
	import { auth } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import { siteConfig } from '$lib/config/site';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState } from '$lib/utils/experience';
	import { formatDate, formatSize } from '$lib/utils/format';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { t as tp } from '$lib/i18n/ns/compute-pools';
	import { t as ta } from '$lib/i18n/ns/admin-ops';
	import { getLocale, intlLocale } from '$lib/i18n/runtime.svelte';
	import RichText from '$lib/i18n/RichText.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import {
		Alert,
		CapacityBar,
		Card,
		EmptyState,
		PageHeader,
		PageShell,
		Pill,
		ResourceToolbar,
		SectionLabel,
		Spark,
		StatTile,
		StatusChip,
		TableShell,
		ToggleGroup,
	} from '$lib/components/ui';
	import type { ChatUsage } from '$lib/api/chatTree';
	import type { DashboardQuotas, QuotaItem, ComputePoolSummary } from '$lib/types/quotas';

	interface FlavorHour {
		flavor: string;
		instance_count: number;
		usage_hours: number;
		vcpus: number;
		ram_mb: number;
		gpu_count: number;
		vcpu_hours: number;
		gpu_hours: number;
	}

	interface InstanceUsage {
		instance_id: string;
		name: string;
		flavor: string;
		state: string;
		hours: number;
		started_at: string | null;
		ended_at: string | null;
		vcpus: number;
		memory_mb: number;
		gpu_count: number;
	}

	interface ForecastEntry {
		current_pct: number | null;
		slope_per_day: number | null;
		projected_pct: number | null;
		days_to_limit: number | null;
		trend_available: boolean;
		series: number[];
	}

	interface GpuQuotaRow extends QuotaItem { gpu_type: string; }

	interface UsageReport {
		range: string;
		start: string;
		end: string;
		stats: {
			instance_hours: number;
			vcpu_hours: number;
			ram_gb_hours: number;
			gpu_hours: number;
			active_instances: number;
			total_instances: number;
		};
		flavor_hours: FlavorHour[];
		instance_usage: InstanceUsage[];
		quota: {
			compute_available: boolean;
			storage_available: boolean;
			instances: QuotaItem;
			vcpus: QuotaItem | null;
			ram_mb: QuotaItem | null;
			volume_gb: QuotaItem;
			volumes: QuotaItem;
			gpu: GpuQuotaRow[];
			gpu_available: boolean;
			compute_pool?: ComputePoolSummary;
		};
		forecast: {
			window_days: number;
			horizon_days: number;
			vcpus: ForecastEntry;
			ram_mb: ForecastEntry;
			volume_gb: ForecastEntry;
			gpu: Record<string, ForecastEntry>;
		};
	}

	/** One quota bar in the forecast panel; `scale` converts raw series units to the displayed unit. */
	interface ForecastRow {
		label: string;
		used: number;
		total: number;
		unit: string;
		limit: number;
		entry: ForecastEntry | null;
		scale: number;
		source?: QuotaItem;
	}

	interface InventoryRow {
		label: string;
		item: QuotaItem;
		unit: string;
	}

	interface InventoryGroup {
		id: string;
		title: string;
		rows: InventoryRow[];
	}

	let data = $state<UsageReport | null>(null);
	let loading = $state(true);
	let error = $state<string | null>(null);
	let period = $state<'7d' | '30d' | '90d'>('30d');
	let inventory = $state<DashboardQuotas | null>(null);
	let inventoryState = $state<'loading' | 'ready' | 'error'>('loading');
	let chatUsage = $state<ChatUsage | null>(null);
	let reportLane: CoalescedRefresh | undefined;
	let auxiliary: [CoalescedRefresh, CoalescedRefresh] | undefined;
	let settledPeriod = $state<typeof period>('30d');
	let chatState = $state<typeof inventoryState>('loading');
	let live = true;

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const privateViewScope = createPrivateViewScope();
	const displayOwner = $derived(JSON.stringify([$privateViewScope, !!$auth.token, sessionScopeKey($auth)]));
	const owns = (owner: string) => live && displayOwner === owner;

	async function fetchReport(current: () => boolean, range: typeof period) {
		if (!current() || !token || !projectId) return;
		const experience = beginExperienceLoad('monitoring', 'page');
		loading = true;
		error = null;
		if (!data) experienceState(experience, 'loading');
		try {
			const report = await api.withExperience(experience).get<UsageReport>(`/api/v1/dashboard/usage-report?range=${range}`, token, projectId);
			if (!current()) { experienceDiscarded(experience, 'stale'); return; }
			data = report;
			settledPeriod = range;
		} catch (reason) {
			if (current()) error = reason instanceof Error ? reason.message : t('usageReport.loadFailed');
			else experienceDiscarded(experience, 'stale');
		} finally {
			if (current()) {
				loading = false;
				experienceState(experience, error ? 'error' : data?.instance_usage.length ? 'ready' : 'empty');
				void experienceApplied(experience, {}, current);
			}
		}
	}

	async function fetchArea<T>(owner: string, path: string, area: 'resource.list' | 'resource.detail', hasValue: () => boolean,
		apply: (value: T) => void, setState: (state: typeof inventoryState) => void) {
		const current = () => owns(owner);
		if (!current() || !token || !projectId) return;
		const experience = beginExperienceLoad('monitoring', area);
		if (!hasValue()) { setState('loading'); experienceState(experience, 'loading'); }
		try {
			const value = await api.withExperience(experience).get<T>(path, token, projectId);
			if (!current()) { experienceDiscarded(experience, 'stale'); return; }
			apply(value);
			setState('ready'); experienceState(experience, 'ready');
		} catch {
			if (!current()) { experienceDiscarded(experience, 'stale'); return; }
			setState('error'); experienceState(experience, 'error');
		}
		void experienceApplied(experience, {}, current);
	}

	onDestroy(() => {
		live = false;
		reportLane?.dispose(); auxiliary?.forEach(lane => lane.dispose());
	});

	$effect(() => {
		const owner = displayOwner;
		untrack(() => {
			data = null; inventory = null; chatUsage = null; error = null;
			loading = !!token && !!projectId;
			inventoryState = chatState = loading ? 'loading' : 'ready';
			for (const model of [observationView0, observationView1]) model.view.reset();
			auxiliary?.forEach(lane => lane.dispose());
			auxiliary = [
				createCoalescedRefresh(() => fetchArea<DashboardQuotas>(owner, '/api/v1/dashboard/quotas', 'resource.list',
					() => !!inventory, value => { inventory = value; }, state => { inventoryState = state; })),
				createCoalescedRefresh(() => fetchArea<ChatUsage>(owner, '/api/v1/chat/usage', 'resource.detail',
					() => !!chatUsage, value => { chatUsage = value; }, state => { chatState = state; })),
			];
			for (const lane of auxiliary) void lane.run();
		});
	});

	$effect(() => {
		const owner = displayOwner;
		const range = period;
		void token;
		let active = true;
		untrack(() => {
			reportLane?.dispose();
			reportLane = createCoalescedRefresh(() => fetchReport(() => active && owns(owner) && period === range, range));
			void reportLane.run();
		});
		return () => { active = false; };
	});

	const ar = createAutoRefresh(() => {
		void reportLane?.run();
		for (const lane of auxiliary ?? []) void lane.run();
	}, {
		storageKey: 'dashboard-usage-report',
		defaultActive: true,
		defaultInterval: 300,
		intervalOptions: [60, 120, 300, 600],
		invokeOnMount: false,
	});

	const days = $derived(settledPeriod === '7d' ? 7 : settledPeriod === '30d' ? 30 : 90);
	const dailyAvg = $derived(data ? Math.round(data.stats.instance_hours / days) : undefined);

	const sortedFlavors = $derived(
		data ? data.flavor_hours.toSorted((a, b) => b.usage_hours - a.usage_hours) : [],
	);

	const attention = $derived.by((): string[] => {
		if (!data) return [];
		const forecast = data.forecast;
		const entries: [string, ForecastEntry][] = [
			['vCPU', forecast.vcpus],
			['RAM', forecast.ram_mb],
			[t('usageReport.resources.blockStorage'), forecast.volume_gb],
			...Object.entries(forecast.gpu).map(([type, entry]): [string, ForecastEntry] => [t('usageReport.resources.gpuType', { type }), entry]),
		];
		return entries
			.filter(
				([, entry]) =>
					(entry.current_pct != null && entry.current_pct >= 80) ||
					(entry.days_to_limit != null && entry.days_to_limit <= forecast.horizon_days),
			)
			.map(([label]) => label);
	});

	const computeRows = $derived.by((): ForecastRow[] => {
		if (!data) return [];
		const cpu = data.quota.vcpus, ram = data.quota.ram_mb;
		if (!cpu || !ram) return [];
		return [
			{ label: cpu.quota_scope === 'domain' ? tp('cpu') : 'vCPU', used: cpu.in_use, total: cpu.limit, unit: '', limit: cpu.limit, entry: data.forecast.vcpus, scale: 1, source: cpu },
			{ label: 'RAM', used: ram.in_use / 1024, total: ram.limit === -1 ? -1 : ram.limit / 1024, unit: 'GB', limit: ram.limit, entry: data.forecast.ram_mb, scale: 1024, source: ram },
		];
	});

	const gpuRows = $derived.by((): ForecastRow[] => {
		if (!data) return [];
		const forecast = data.forecast;
		return data.quota.gpu.map((row) => ({
			label: t('usageReport.resources.gpuType', { type: row.gpu_type }),
			used: row.in_use,
			total: row.limit,
			unit: '',
			limit: row.limit,
			entry: forecast.gpu[row.gpu_type] ?? null,
			scale: 1,
			source: row,
		}));
	});

	const storageRows = $derived.by((): ForecastRow[] => {
		if (!data) return [];
		const { quota, forecast } = data;
		return [
			{ label: t('usageReport.resources.capacity'), used: quota.volume_gb.in_use, total: quota.volume_gb.limit, unit: 'GB', limit: quota.volume_gb.limit, entry: forecast.volume_gb, scale: 1 },
			{ label: t('usageReport.resources.volumeCount'), used: quota.volumes.in_use, total: quota.volumes.limit, unit: '', limit: quota.volumes.limit, entry: null, scale: 1 },
		];
	});

	function isQuotaItem(value: unknown): value is QuotaItem {
		return (
			typeof value === 'object' &&
			value !== null &&
			typeof (value as QuotaItem).limit === 'number' &&
			typeof (value as QuotaItem).in_use === 'number'
		);
	}

	/** Keep only entries the quota view actually returned as `{ limit, in_use }`. */
	function quotaRows(entries: [string, unknown, string?][]): InventoryRow[] {
		return entries.flatMap(([label, value, unit = '']) => (isQuotaItem(value) ? [{ label, item: value, unit }] : []));
	}

	const inventoryGroups = $derived.by((): InventoryGroup[] => {
		if (!inventory) return [];
		const { compute, storage, network, file_storage: files } = inventory;
		const groups: InventoryGroup[] = [
			{
				id: 'network',
				title: t('usageReport.resources.network'),
				rows: quotaRows([
					[t('usageReport.resources.floatingIp'), network?.floatingip],
					[t('usageReport.resources.network'), network?.network],
					[t('usageReport.resources.subnet'), network?.subnet],
					[t('usageReport.resources.port'), network?.port],
					[t('usageReport.resources.router'), network?.router],
					[t('usageReport.resources.securityGroup'), network?.security_group],
					[t('usageReport.resources.securityGroupRule'), network?.security_group_rule],
				]),
			},
			{
				id: 'storage',
				title: t('usageReport.resources.blockStorage'),
				rows: data?.quota.storage_available === false ? [] : quotaRows([
					[t('usageReport.resources.volume'), storage?.volumes],
					[t('usageReport.resources.snapshot'), storage?.snapshots],
					[t('usageReport.resources.backup'), storage?.backups],
					[t('usageReport.resources.backupCapacity'), storage?.backup_gigabytes, 'GB'],
				]),
			},
			{
				id: 'compute',
				title: t('usageReport.resources.computeLimit'),
				rows: data?.quota.compute_available === false ? [] : quotaRows([
					[t('usageReport.resources.instance'), compute?.instances],
					[t('usageReport.resources.serverGroup'), compute?.server_groups],
				]),
			},
		];
		// Disabled Manila returns a flat sentinel instead of per-resource entries.
		if ($siteConfig.services.manila && typeof files?.shares === 'object') {
			groups.push({
				id: 'files',
				title: t('usageReport.resources.fileStorage'),
				rows: quotaRows([
					[t('usageReport.resources.share'), files.shares],
					[t('usageReport.resources.capacity'), files.gigabytes, 'GB'],
					[t('usageReport.resources.shareNetwork'), files.share_networks],
					[t('usageReport.resources.snapshotCapacity'), files.snapshot_gigabytes, 'GB'],
				]),
			});
		}
		return groups.filter((group) => group.rows.length > 0);
	});

	const objectStorage = $derived(inventory?.object_storage ?? null);
	const database = $derived(inventory?.database ?? null);

	function optionalUsageUnavailable(section: 'database' | 'object_storage'): string {
		return ta(inventory?.disabled_sections.includes(section) ? 'overview.availability.disabled' : 'overview.availability.unknown');
	}

	function formatAmount(value: number, scale = 1): string {
		return (value / scale).toLocaleString(intlLocale(), { maximumFractionDigits: 2 });
	}

	function formatValue(value: number, fractionDigits?: number): string {
		return (fractionDigits == null ? value : Number(value.toFixed(fractionDigits))).toLocaleString(intlLocale(), {
			useGrouping: false,
			minimumFractionDigits: fractionDigits ?? 0,
			maximumFractionDigits: fractionDigits ?? 20,
		});
	}

	function formatRangeDate(value: string): string {
		if (getLocale() === 'ko') return value;
		return new Date(value).toLocaleDateString(intlLocale(), { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: 'UTC' });
	}

	function forecastText(row: ForecastRow, horizon: number): string {
		const entry = row.entry;
		if (!entry) return '';
		if (row.source?.quota_scope === 'domain') return t('usageReport.forecast.noTrend');
		if (row.limit === -1) return t('usageReport.forecast.unlimited');
		if (!entry.trend_available || entry.slope_per_day == null) return t('usageReport.forecast.noTrend');
		return t('usageReport.forecast.summary', {
			projection: entry.projected_pct != null ? 'available' : 'none',
			horizon,
			percent: entry.projected_pct == null ? '' : formatValue(entry.projected_pct),
			slope: `${entry.slope_per_day >= 0 ? '+' : ''}${formatAmount(entry.slope_per_day, row.scale)}`,
			unit: row.unit,
			limit: entry.days_to_limit === 0 ? 'reached' : entry.days_to_limit != null ? 'upcoming' : 'none',
			days: entry.days_to_limit ?? 0,
		});
	}

	const observationView0 = createObservationView(() => (sortedFlavors), () => ([{ key: 'flavor', label: t('usageReport.columns.flavor'), value: row => row.flavor }, { key: 'cpu', label: 'vCPU', value: row => row.vcpus }, { key: 'ram', label: 'RAM(GB)', value: row => row.ram_mb / 1024 }, { key: 'hours', label: t('usageReport.columns.usageHours'), value: row => row.usage_hours }, { key: 'vcpuHours', label: 'vCPU·h', value: row => row.vcpu_hours }, { key: 'count', label: t('usageReport.columns.vmCount'), value: row => row.instance_count }]));
	const observationView1 = createObservationView(() => (data?.instance_usage ?? []), () => ([{ key: 'instance', label: t('usageReport.resources.instance'), value: row => row.name }, { key: 'flavor', label: t('usageReport.columns.flavor'), value: row => row.flavor }, { key: 'status', label: t('usageReport.columns.status'), value: row => row.state }, { key: 'started', label: t('usageReport.columns.started'), value: row => row.started_at }, { key: 'hours', label: t('usageReport.columns.usageHours'), value: row => row.hours }, { key: 'cpu', label: 'vCPU', value: row => row.vcpus }, { key: 'gpu', label: 'GPU', value: row => row.gpu_count }]));
</script>

{#snippet usageReportTableState(sourceCount: number)}
	{#if loading && !data}
		<LoadingState variant="section" label={tl('state.loadingNamed', { name: t('usageReport.title') })} />
	{:else if error && !data}
		<Alert tone="danger">{error}</Alert>
	{:else if !data}
		<EmptyState headline={t('usageReport.empty.title')} description={t('usageReport.empty.description')} />
	{:else if sourceCount === 0}
<div class="mt-6 py-6 text-center text-sm text-ink-2">{t('usageReport.noData')}</div>
	{:else}<p class="text-sm text-ink-2" role="status">{tl('table.noMatches')}</p>
	{/if}
{/snippet}


{#snippet amount(text: string)}<span>{text}</span>{/snippet}

{#snippet forecastRow(row: ForecastRow, horizon: number)}
	<div class="space-y-1.5">
		<CapacityBar label={row.label} used={row.used} total={row.total} unit={row.unit} size="sm" />
		{#if row.source?.quota_scope === 'domain'}
			<p class="break-words text-xs text-ink-2">{tp('domainQuotaTitle')}</p>
			<dl class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">
				<div><dt class="inline">{tp('remaining')}: </dt><dd class="inline tabular-nums">{row.source.available == null ? tp('unknown') : row.source.available === -1 ? tp('unlimited') : formatAmount(row.source.available, row.scale)} {row.unit}</dd></div>
				{#if row.source.project_limit != null}<div><dt class="inline">{tp('projectCaps')}: </dt><dd class="inline tabular-nums">{row.source.project_in_use == null ? tp('unknown') : formatAmount(row.source.project_in_use, row.scale)} / {row.source.project_limit === -1 ? tp('unlimited') : formatAmount(row.source.project_limit, row.scale)} {row.unit}</dd></div>{/if}
			</dl>
		{/if}
		{#if row.entry}
			<p class="text-xs text-ink-2 tabular-nums">{forecastText(row, horizon)}</p>
			{#if row.entry.series.length >= 2 && row.source?.quota_scope !== 'domain'}
				<div class="space-y-1">
					<Spark data={row.entry.series} height={24} class="w-full" />
					<p class="text-xs text-ink-2 tabular-nums">
						<RichText segments={t.rich('usageReport.forecast.range', { min: formatAmount(Math.min(...row.entry.series), row.scale), max: formatAmount(Math.max(...row.entry.series), row.scale), unit: row.unit })} tags={{ min: amount, max: amount }} />
					</p>
				</div>
			{/if}
		{/if}
	</div>
{/snippet}

<PageShell class="space-y-6">
	<PageHeader
		breadcrumb={t('usageReport.breadcrumb')}
		title={t('usageReport.title')}
		subtitle={data ? t('usageReport.subtitleRange', { start: formatRangeDate(data.start), end: formatRangeDate(data.end) }) : t('usageReport.subtitle')}
	/>
	<ResourceToolbar label={t('usageReport.toolbarLabel')}>
		{#snippet filters()}
			<ToggleGroup
				value={period}
				options={[
					{ value: '7d', label: t('usageReport.period', { days: 7 }) },
					{ value: '30d', label: t('usageReport.period', { days: 30 }) },
					{ value: '90d', label: t('usageReport.period', { days: 90 }) },
				]}
				onchange={(next) => { period = next as typeof period; }}
				ariaLabel={t('usageReport.periodLabel')}
			/>
		{/snippet}
		{#snippet actions()}
			<button
				type="button"
				onclick={() => { ar.active = !ar.active; }}
				class="min-h-8 rounded-md border border-line-2 px-3 text-xs font-medium text-ink-2 transition-colors hover:bg-surface-selected hover:text-ink-0"
				aria-pressed={ar.active}
			>{t('usageReport.autoRefresh', { state: ar.active ? 'on' : 'off' })}</button>
		{/snippet}
	</ResourceToolbar>

	{#if error && data}<Alert tone="danger">{error} · {tl('table.lastSuccessfulRead')}</Alert>{/if}
	{#if data || loading}
		<!-- KPI StatTiles -->
		<div class="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3">
			<StatTile
				label={t('usageReport.stats.instanceHours')}
				value={data?.stats.instance_hours}
				format={value => formatValue(value, 1)}
				loading={loading && !data}
				unit="h"
				accent="blue"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<circle cx="12" cy="12" r="10"/>
						<polyline points="12 6 12 12 16 14"/>
					</svg>
				{/snippet}
			</StatTile>

			<StatTile
				label={t('usageReport.stats.dailyInstanceHours')}
				value={dailyAvg}
				loading={loading && !data}
				unit={t('usageReport.stats.hoursPerDay')}
				accent="cyan"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/>
						<line x1="16" y1="2" x2="16" y2="6"/>
						<line x1="8" y1="2" x2="8" y2="6"/>
						<line x1="3" y1="10" x2="21" y2="10"/>
					</svg>
				{/snippet}
			</StatTile>

			<StatTile
				label={t('usageReport.stats.activeInstances')}
				value={data?.stats.active_instances}
				loading={loading && !data}
				unit={data ? t('usageReport.stats.periodTotal', { count: formatValue(data.stats.total_instances) }) : undefined}
				accent="emerald"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<rect x="2" y="3" width="20" height="14" rx="2"/>
						<line x1="8" y1="21" x2="16" y2="21"/>
						<line x1="12" y1="17" x2="12" y2="21"/>
					</svg>
				{/snippet}
			</StatTile>

			<StatTile
				label={t('usageReport.stats.vcpuHours')}
				value={data?.stats.vcpu_hours}
				format={value => formatValue(value, 1)}
				loading={loading && !data}
				unit="vCPU·h"
				accent="violet"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
					</svg>
				{/snippet}
			</StatTile>

			<StatTile
				label={t('usageReport.stats.ramHours')}
				value={data?.stats.ram_gb_hours}
				format={value => formatValue(value, 1)}
				loading={loading && !data}
				unit="GB·h"
				accent="teal"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<rect x="2" y="7" width="20" height="10" rx="2"/>
						<line x1="6" y1="17" x2="6" y2="20"/>
						<line x1="12" y1="17" x2="12" y2="20"/>
						<line x1="18" y1="17" x2="18" y2="20"/>
					</svg>
				{/snippet}
			</StatTile>

			<StatTile
				label={t('usageReport.stats.gpuHours')}
				value={data?.stats.gpu_hours}
				format={value => formatValue(value, 1)}
				loading={loading && !data}
				unit="GPU·h"
				accent="amber"
				flat
			>
				{#snippet icon()}
					<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
						<rect x="4" y="4" width="16" height="16" rx="2"/>
						<rect x="9" y="9" width="6" height="6"/>
						<line x1="9" y1="1" x2="9" y2="4"/>
						<line x1="15" y1="1" x2="15" y2="4"/>
						<line x1="9" y1="20" x2="9" y2="23"/>
						<line x1="15" y1="20" x2="15" y2="23"/>
					</svg>
				{/snippet}
			</StatTile>
		</div>

		{#if data && attention.length > 0}
			<Alert tone="warning" title={t('usageReport.quotaWarning.title')}>
				{t('usageReport.quotaWarning.body', { resources: attention.join(', '), days: formatValue(data.forecast.horizon_days) })}
			</Alert>
		{/if}
	{/if}

		<div class="grid grid-cols-1 gap-3.5 lg:grid-cols-[2fr_1fr]">
			<Card padding="lg" class="min-w-0">
				<div class="flex flex-wrap items-baseline gap-2">
					<h2 class="text-[length:var(--type-support)] font-medium uppercase tracking-[0.12em] text-ink-2">{t('usageReport.flavors.title')}</h2>
					<span class="text-[length:var(--type-support)] text-ink-2">{t('usageReport.flavors.count', { count: sortedFlavors.length })}</span>
				</div>
					<ObservationTable model={observationView0} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable embedded class="mt-4">{#snippet cards()}{#if !tableView.rows.length}{@render usageReportTableState(sortedFlavors.length)}{/if}{#each tableView.rows as f (f.flavor)}<CompactResourceCard>
						<div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-mono">{f.flavor}</h3>{#if f.gpu_count > 0}<Pill tone="accent">{t('usageReport.flavors.gpuCount', { count: formatValue(f.gpu_count) })}</Pill>{/if}</div><p class="text-sm tabular-nums">{t('usageReport.columns.usageHours')}: {formatValue(f.usage_hours, 1)}</p><p class="text-xs">{t('usageReport.columns.vmCount')}: {formatValue(f.instance_count)}</p>
						{#snippet details()}<p class="text-xs">vCPU: {formatValue(f.vcpus)} · RAM(GB): {formatValue(Math.round(f.ram_mb / 1024))}</p><p class="text-xs">vCPU·h: {formatValue(f.vcpu_hours, 1)}</p>{/snippet}
					</CompactResourceCard>{/each}{/snippet}
					<TableShell density="compact" class="mt-4">
						<table>
							<thead>
								<tr>
									<TableColumnHeader view={tableView} columnKey="flavor" />
									<TableColumnHeader view={tableView} columnKey="cpu" />
									<TableColumnHeader view={tableView} columnKey="ram" />
									<TableColumnHeader view={tableView} columnKey="hours" />
									<TableColumnHeader view={tableView} columnKey="vcpuHours" />
									<TableColumnHeader view={tableView} columnKey="count" />
								</tr>
							</thead>
							<tbody class="motion-stagger">
								{#if !tableView.rows.length}<TablePlaceholderRow colspan={6}>{@render usageReportTableState(sortedFlavors.length)}</TablePlaceholderRow>{/if}
								{#each tableView.rows as f (f.flavor)}
									<tr in:rowEnter out:rowExit use:rowChanged={f}>
										<td>
											<div class="flex items-center gap-2">
												<span class="font-mono text-ink-0">{f.flavor}</span>
												{#if f.gpu_count > 0}
													<Pill tone="accent">{t('usageReport.flavors.gpuCount', { count: formatValue(f.gpu_count) })}</Pill>
												{/if}
											</div>
										</td>
										<td class="tabular-nums text-ink-2">{formatValue(f.vcpus)}</td>
										<td class="tabular-nums text-ink-2">{formatValue(Math.round(f.ram_mb / 1024))}</td>
										<td class="font-medium tabular-nums text-ink-0">{formatValue(f.usage_hours, 1)}</td>
										<td class="tabular-nums text-ink-2">{formatValue(f.vcpu_hours, 1)}</td>
										<td class="tabular-nums text-ink-2">{formatValue(f.instance_count)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</TableShell>
					</ResponsiveTable>
{/snippet}
</ObservationTable>
			</Card>
			{#if data}

			<Card padding="lg" class="flex min-w-0 flex-col gap-4">
				<div class="flex flex-wrap items-baseline gap-2">
					<h2 class="text-[length:var(--type-support)] font-medium uppercase tracking-[0.12em] text-ink-2">{t('usageReport.forecast.title')}</h2>
					<span class="text-[length:var(--type-support)] text-ink-2">{t('usageReport.forecast.window', { days: data.forecast.window_days })}</span>
				</div>
				{#if data.quota.compute_pool?.state === 'paused' || data.quota.compute_pool?.state === 'unavailable'}<Alert flat tone="warning">{tp(data.quota.compute_pool.state === 'paused' ? 'pauseHelp' : 'domainUnavailable')}</Alert>{/if}

				<div class="space-y-3">
					<SectionLabel>{t('usageReport.resources.compute')}</SectionLabel>
					{#if data.quota.compute_available === false}
						<p class="text-xs text-ink-2">{t('usageReport.forecast.computeFailed')}</p>
					{:else}
						{#each computeRows as row (row.label)}
							{@render forecastRow(row, data.forecast.horizon_days)}
						{/each}
					{/if}
				</div>

				<div class="space-y-3">
					<SectionLabel>GPU</SectionLabel>
					{#if data.quota.gpu_available === false}
						<p class="text-xs text-ink-2">{t('usageReport.forecast.gpuFailed')}</p>
					{:else if gpuRows.length === 0}
						<p class="text-xs text-ink-2">{t('usageReport.forecast.noGpuQuota')}</p>
					{:else}
						{#each gpuRows as row (row.label)}
							{@render forecastRow(row, data.forecast.horizon_days)}
						{/each}
					{/if}
				</div>

				<div class="space-y-3">
					<SectionLabel>{t('usageReport.resources.blockStorage')}</SectionLabel>
					{#if data.quota.storage_available === false}
						<p class="text-xs text-ink-2">{t('usageReport.forecast.storageFailed')}</p>
					{:else}
						{#each storageRows as row (row.label)}
							{@render forecastRow(row, data.forecast.horizon_days)}
						{/each}
					{/if}
				</div>

				<p class="mt-auto text-xs text-ink-2">
					{t('usageReport.forecast.description', { window: formatValue(data.forecast.window_days), horizon: formatValue(data.forecast.horizon_days) })}
				</p>
			</Card>
			{/if}
		</div>

		<Card padding="lg">
			<div class="flex flex-wrap items-baseline gap-2">
				<h2 class="text-[length:var(--type-support)] font-medium uppercase tracking-[0.12em] text-ink-2">{t('usageReport.instances.title')}</h2>
				{#if data}<AnimatedNumber class="text-[length:var(--type-support)] text-ink-2" value={data.instance_usage.length} format={count => t('usageReport.instances.top', { count: formatValue(count) })} />{/if}
			</div>
				<ObservationTable model={observationView1} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable embedded class="mt-4">{#snippet cards()}{#if !tableView.rows.length}{@render usageReportTableState(data?.instance_usage.length ?? 0)}{/if}{#each tableView.rows as row (row.instance_id)}<CompactResourceCard>
					<div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">{row.name || t('usageReport.missingValue')}</h3><StatusChip status={row.state} /></div><p class="text-sm tabular-nums">{t('usageReport.columns.usageHours')}: {formatValue(row.hours, 1)}</p>{#if row.ended_at}<Pill tone="neutral">{t('usageReport.instances.deleted')}</Pill>{/if}
					{#snippet details()}<p class="text-xs font-mono">{row.instance_id}</p><p class="text-xs">{t('usageReport.columns.flavor')}: {row.flavor}</p><p class="text-xs">{t('usageReport.columns.started')}: {row.started_at ? formatDate(row.started_at) : t('usageReport.missingValue')}</p><p class="text-xs">vCPU: {formatValue(row.vcpus)} · GPU: {row.gpu_count ? formatValue(row.gpu_count) : t('usageReport.missingValue')}</p>{/snippet}
				</CompactResourceCard>{/each}{/snippet}
				<TableShell density="compact" class="mt-4">
					<table>
						<thead>
							<tr>
								<TableColumnHeader view={tableView} columnKey="instance" />
								<TableColumnHeader view={tableView} columnKey="flavor" />
								<TableColumnHeader view={tableView} columnKey="status" />
								<TableColumnHeader view={tableView} columnKey="started" />
								<TableColumnHeader view={tableView} columnKey="hours" />
								<TableColumnHeader view={tableView} columnKey="cpu" />
								<TableColumnHeader view={tableView} columnKey="gpu" />
							</tr>
						</thead>
						<tbody class="motion-stagger">
							{#if !tableView.rows.length}<TablePlaceholderRow colspan={7}>{@render usageReportTableState(data?.instance_usage.length ?? 0)}</TablePlaceholderRow>{/if}
							{#each tableView.rows as row (row.instance_id)}
								<tr in:rowEnter out:rowExit use:rowChanged={row}>
									<td>
										<div class="text-ink-0">{row.name || t('usageReport.missingValue')}</div>
										<div class="font-mono text-xs text-ink-2">{row.instance_id.slice(0, 8)}</div>
									</td>
									<td class="font-mono text-ink-2">{row.flavor}</td>
									<td>
										<div class="flex items-center gap-1.5">
											<StatusChip status={row.state} />
											{#if row.ended_at}
												<Pill tone="neutral">{t('usageReport.instances.deleted')}</Pill>
											{/if}
										</div>
									</td>
									<td class="tabular-nums text-ink-2">{row.started_at ? formatDate(row.started_at) : t('usageReport.missingValue')}</td>
									<td class="font-medium tabular-nums text-ink-0">{formatValue(row.hours, 1)}</td>
									<td class="tabular-nums text-ink-2">{formatValue(row.vcpus)}</td>
									<td class="tabular-nums text-ink-2">{row.gpu_count ? formatValue(row.gpu_count) : t('usageReport.missingValue')}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</TableShell>
				</ResponsiveTable>
{/snippet}
</ObservationTable>
		</Card>
		{#if inventory || inventoryState !== 'ready'}

		<Card padding="lg">
			<div class="flex flex-wrap items-baseline gap-2">
				<h2 class="text-[length:var(--type-support)] font-medium uppercase tracking-[0.12em] text-ink-2">{t('usageReport.inventory.title')}</h2>
				<span class="text-[length:var(--type-support)] text-ink-2">{t('usageReport.inventory.meta')}</span>
			</div>
			<div class="mt-4">
				{#if inventoryState === 'loading'}
					<LoadingState variant="section" label={tl('state.loadingNamed', { name: t('usageReport.inventory.title') })} />
				{/if}
				{#if inventoryState === 'error'}
					<Alert flat tone="warning">{t('usageReport.inventory.loadFailed')}{inventory ? ` · ${tl('table.lastSuccessfulRead')}` : ''}</Alert>
				{/if}
				{#if inventory}
					<div class="grid grid-cols-1 gap-3.5 md:grid-cols-2 lg:grid-cols-3">
						{#each inventoryGroups as group (group.id)}
							<section class="space-y-2.5" aria-label={group.title}>
								<SectionLabel>{group.title}</SectionLabel>
								{#each group.rows as row (row.label)}
									<CapacityBar label={row.label} used={row.item.in_use} total={row.item.limit} unit={row.unit} size="xs" />
								{/each}
								{#if group.id === 'compute' && data?.quota.compute_available !== false && isQuotaItem(inventory?.compute.key_pairs)}
									<dl class="border-t border-line pt-2.5">
										<div class="flex flex-wrap items-baseline justify-between gap-2 text-sm">
											<dt class="text-ink-2">{t('usageReport.inventory.keyPairLimit')}</dt>
											<dd class="tabular-nums text-ink-0">{inventory.compute.key_pairs.limit === -1 ? t('usageReport.forecast.unlimited') : formatValue(inventory.compute.key_pairs.limit)}</dd>
										</div>
									</dl>
								{/if}
							</section>
						{/each}
						{#if $siteConfig.services.swift}
							<section class="space-y-2.5" aria-label={t('usageReport.resources.objectStorage')}>
								<SectionLabel>{t('usageReport.resources.objectStorage')}</SectionLabel>
								{#if objectStorage}
								<dl class="divide-y divide-line border-t border-line">
									<div class="flex flex-wrap items-baseline justify-between gap-2 py-2.5 text-sm"><dt class="text-ink-2">{t('usageReport.resources.container')}</dt><dd class="tabular-nums text-ink-0">{objectStorage.container_count.toLocaleString(intlLocale())}</dd></div>
									<div class="flex flex-wrap items-baseline justify-between gap-2 py-2.5 text-sm"><dt class="text-ink-2">{t('usageReport.resources.object')}</dt><dd class="tabular-nums text-ink-0">{objectStorage.object_count.toLocaleString(intlLocale())}</dd></div>
									<div class="flex flex-wrap items-baseline justify-between gap-2 py-2.5 text-sm"><dt class="text-ink-2">{t('usageReport.resources.usage')}</dt><dd class="tabular-nums text-ink-0">{objectStorage.bytes_used > 0 ? formatSize(objectStorage.bytes_used) : `${formatValue(0)} B`}</dd></div>
								</dl>
								{:else}
									<p class="text-sm text-ink-2">{optionalUsageUnavailable('object_storage')}</p>
								{/if}
							</section>
						{/if}
						{#if $siteConfig.services.trove}
							<section class="space-y-2.5" aria-label={t('usageReport.resources.database')}>
								<SectionLabel>{t('usageReport.resources.database')}</SectionLabel>
								<dl class="border-t border-line pt-2.5">
									<div class="flex flex-wrap items-baseline justify-between gap-2 text-sm"><dt class="text-ink-2">{t('usageReport.resources.dbInstance')}</dt><dd class="tabular-nums text-ink-0">{database?.instances_count == null ? optionalUsageUnavailable('database') : formatValue(database.instances_count)}</dd></div>
								</dl>
							</section>
						{/if}
					</div>
				{/if}
			</div>
		</Card>

	{/if}

		<!-- LLM 채팅 사용량 (빌트인) -->
		{#if chatUsage?.found || chatState !== 'ready'}
			<Card padding="lg">
				<div class="flex flex-wrap items-baseline gap-2">
					<h2 class="text-[length:var(--type-support)] font-medium uppercase tracking-[0.12em] text-ink-2">{t('usageReport.chat.title')}</h2>
					<span class="text-[length:var(--type-support)] text-ink-2">{t('usageReport.chat.meta')}</span>
				</div>
				{#if chatState === 'loading'}
					<LoadingState variant="section" label={tl('state.loadingNamed', { name: t('usageReport.chat.title') })} />
				{:else if chatState === 'error'}
					<Alert flat tone="warning">{t('usageReport.loadFailed')}{chatUsage?.found ? ` · ${tl('table.lastSuccessfulRead')}` : ''}</Alert>
				{/if}
				{#if chatUsage?.found}
				<dl class="mt-4 divide-y divide-line border-t border-line">
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.monthTokens')}</dt><dd class="tabular-nums text-ink-0">{(chatUsage.month_prompt_tokens + chatUsage.month_completion_tokens).toLocaleString(intlLocale())}</dd></div>
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.inputTokens')}</dt><dd class="tabular-nums text-ink-0"><AnimatedNumber value={chatUsage.month_prompt_tokens} format={n => n.toLocaleString(intlLocale())} /></dd></div>
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.outputTokens')}</dt><dd class="tabular-nums text-ink-0"><AnimatedNumber value={chatUsage.month_completion_tokens} format={n => n.toLocaleString(intlLocale())} /></dd></div>
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.monthCredits')}</dt><dd class="tabular-nums text-ink-0"><AnimatedNumber value={chatUsage.month_credited_cost} format={n => n.toLocaleString(intlLocale())} /></dd></div>
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.monthRequests')}</dt><dd class="tabular-nums text-ink-0">{formatValue(chatUsage.month_request_count)}</dd></div>
					<div class="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm"><dt class="text-ink-2">{t('usageReport.chat.monthQuota')}</dt><dd class="tabular-nums text-ink-0">{t('usageReport.chat.quotaValue', { used: chatUsage.quota_used.toLocaleString(intlLocale()), max: chatUsage.quota_max.toLocaleString(intlLocale()) })}</dd></div>
				</dl>
				{/if}
			</Card>
		{/if}
</PageShell>
