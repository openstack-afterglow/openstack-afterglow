<script lang="ts">
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { onDestroy, untrack } from 'svelte';
	import { auth, authReady } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState } from '$lib/utils/experience';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import UsageExtensionReview from '$lib/components/instance/UsageExtensionReview.svelte';
	import {
		Alert,
		AnimatedNumber,
		EmptyState,
		PageHeader,
		PageShell,
		Pill,
		QuotaBar,
		ResourceToolbar,
		SectionHeader,
		Spark,
		StatusChip,
		ToggleGroup,
	} from '$lib/components/ui';

	interface TopInstance {
		id: string;
		name: string;
		flavor_name: string;
		flavor_display_name?: string | null;
		vcpus: number;
		ram_mb: number;
		disk_gb: number;
		status: string;
		usage_hours: number;
		cpu_pct?: number | null;
		ram_pct?: number | null;
		cpu_source: string | null;
		ram_source: string | null;
		cpu_status: string;
		ram_status: string;
		cpu_native_status: string | null;
		ram_native_status: string | null;
	}

	interface UsageStats {
		range: string;
		top_instances: TopInstance[];
	}

	interface TrendSeries {
		data: number[];
		points: number;
		available: boolean;
		source: string | null;
		status: string;
		native_status: string | null;
	}

	interface TrendData {
		vcpu: TrendSeries;
		memory: TrendSeries;
		storage: TrendSeries;
		network: TrendSeries & { unit: string };
		monitoring_available: boolean;
		scope?: 'native_policy';
		range: '24h' | '7d' | '14d';
	}

	let data = $state<UsageStats | null>(null);
	let trendData = $state<TrendData | null>(null);
	let loading = $state(true);
	let error = $state<string | null>(null);
	let trendLoading = $state(true);
	let trendError = $state(false);
	let loadGeneration = 0;
	let statsController: AbortController | null = null;
	let trendController: AbortController | null = null;
	let visibleOwner = $state<string | null>(null);
	let visibleContext = $state<string | null>(null);
	let initialContext = $state<string | null>(null);
	let period = $state<'24h' | '7d' | '30d'>('7d');

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const trendRange = $derived<'24h' | '7d' | '14d'>(period === '30d' ? '14d' : period);
	const owner = $derived(JSON.stringify([$authReady, token, $auth.sessionId, $auth.userId, $auth.identityDomainId, $auth.domainId, projectId]));
	const context = $derived(JSON.stringify([owner, period]));

	function fetchData() {
		if (!$authReady || !token || !projectId || visibleContext !== context) return;
		if (!statsController) void fetchStats(token, projectId, period);
		if (!trendController) void fetchTrend(token, projectId, trendRange);
	}

	async function fetchStats(token: string, project: string, range: typeof period) {
		const controller = statsController = new AbortController();
		const generation = loadGeneration;
		const requestContext = context;
		const owns = () => loadGeneration === generation && requestContext === context && statsController === controller;
		const experience = beginExperienceLoad('monitoring', 'page');
		loading = !data;
		error = null;
		if (loading) experienceState(experience, 'loading');
		try {
			const value = await api.withExperience(experience).get<UsageStats>(`/api/v1/dashboard/usage-stats?range=${range}`, token, project, { signal: controller.signal });
			if (!owns()) { experienceDiscarded(experience, 'stale'); return; }
			if (value.range !== range) throw new Error(t('usage.loadFailed'));
			data = value;
		} catch (reason) {
			if (owns()) error = reason instanceof Error ? reason.message : t('usage.loadFailed');
			else experienceDiscarded(experience, 'stale');
		} finally {
			if (owns()) {
				loading = false;
				experienceState(experience, error || !data ? 'error' : data.top_instances.length === 0 ? 'empty' : 'ready');
				void experienceApplied(experience, {}, () => loadGeneration === generation && requestContext === context);
				statsController = null;
			}
		}
	}

	async function fetchTrend(token: string, project: string, range: typeof trendRange) {
		const controller = trendController = new AbortController();
		const generation = loadGeneration;
		const requestContext = context;
		const owns = () => loadGeneration === generation && requestContext === context && trendController === controller;
		const experience = beginExperienceLoad('monitoring', 'resource.detail');
		trendLoading = !trendData;
		trendError = false;
		if (trendLoading) experienceState(experience, 'loading');
		try {
			const value = await api.withExperience(experience).get<TrendData>(`/api/v1/dashboard/metrics/trend?range=${range}`, token, project, { signal: controller.signal });
			if (!owns()) { experienceDiscarded(experience, 'stale'); return; }
			if (value.range !== range) throw new Error(t('overview.metricsFailed'));
			trendData = value;
		} catch {
			if (owns()) trendError = true;
			else experienceDiscarded(experience, 'stale');
		} finally {
			if (owns()) {
				trendLoading = false;
				experienceState(experience, trendError || !trendData ? 'error' : [trendData.vcpu, trendData.memory, trendData.storage, trendData.network].some((series) => series.data.length > 0) ? 'ready' : 'empty');
				void experienceApplied(experience, {}, () => loadGeneration === generation && requestContext === context);
				trendController = null;
			}
		}
	}

	function invalidateReads() {
		loadGeneration += 1;
		statsController?.abort();
		trendController?.abort();
		statsController = trendController = null;
	}

	$effect.pre(() => {
		const nextContext = context;
		const nextOwner = owner;
		untrack(() => {
			if (nextContext === visibleContext) return;
			invalidateReads();
			if (nextOwner !== visibleOwner) {
				data = null;
				trendData = null;
				visibleOwner = nextOwner;
			}
			error = null;
			trendError = false;
			loading = !data;
			trendLoading = !trendData;
			visibleContext = nextContext;
			initialContext = null;
		});
	});

	$effect(() => {
		const nextContext = context;
		if (!$authReady || !token || !projectId || visibleContext !== nextContext || initialContext === nextContext) return;
		initialContext = nextContext;
		untrack(fetchData);
	});

	onDestroy(invalidateReads);

	const ar = createAutoRefresh(fetchData, {
		storageKey: 'dashboard-usage',
		defaultActive: true,
		defaultInterval: 60,
		invokeOnMount: false,
	});

	function isGpu(flavorName: string): boolean {
		const lower = flavorName.toLowerCase();
		return lower.startsWith('g1.') || lower.startsWith('gpu');
	}

	function telemetryStatus(status: string): string {
		if (status === 'partial') return t('telemetry.partial');
		if (status === 'not_configured') return t('usage.notConfigured');
		if (status === 'forbidden') return t('telemetry.forbidden');
		if (status === 'unavailable') return t('telemetry.unavailable');
		return t('telemetry.noData');
	}

	function usageValue(value: number | null | undefined, status: string): number | null {
		return value != null && (status === 'available' || status === 'partial') ? value : null;
	}

	const instanceRanks = $derived(new Map((data?.top_instances ?? []).map((instance, index) => [instance.id, index + 1])));
	const observationView0 = createObservationView(() => (data?.top_instances ?? []), () => ([{ key: 'rank', label: '#', value: row => instanceRanks.get(row.id) }, { key: 'instance', label: t('usage.instance'), value: row => row.name }, { key: 'flavor', label: t('usage.flavor'), value: row => row.flavor_display_name || row.flavor_name }, { key: 'cpu', label: 'vCPU', value: row => usageValue(row.cpu_pct, row.cpu_status) }, { key: 'ram', label: 'RAM', value: row => usageValue(row.ram_pct, row.ram_status) }, { key: 'status', label: t('usage.status'), value: row => row.status }]));
</script>

{#snippet usageTableState()}
	{#if loading && !data}
		<LoadingState variant="table" columns={6} label={tl('state.loadingNamed', { name: t('usage.title') })} />
	{:else if error}
		<Alert tone="danger">{error}</Alert>
	{:else if !data}
		<EmptyState headline={t('usage.noData')} description={t('usage.noDataHelp')} />
	{:else if !data.top_instances.length}
<div class="mt-6 text-center text-sm text-ink-2 py-6">{t('usage.empty')}</div>
	{:else}<p class="text-sm text-ink-2" role="status">{tl('table.noMatches')}</p>
	{/if}
{/snippet}


	{#snippet usageTelemetry(status: string, hasValue: boolean)}
		{#if !hasValue || status !== 'available'}
			<p class="mt-1 text-xs text-ink-2">{telemetryStatus(status)}</p>
		{/if}
	{/snippet}
<PageShell class="space-y-6">
	<PageHeader breadcrumb={t('usage.breadcrumb')} title={t('usage.title')} subtitle={$auth.projectName ?? $auth.domainName ?? '—'} />
	<UsageExtensionReview />
	{#if $auth.projectId}
	<ResourceToolbar label={t('usage.toolbar')}>
		{#snippet filters()}
			<ToggleGroup
				value={period}
				options={[
					{ value: '24h', label: '24h' },
					{ value: '7d', label: '7d' },
					{ value: '30d', label: '30d' },
				]}
				onchange={(next) => { period = next as typeof period; }}
				ariaLabel={t('usage.period')}
			/>
		{/snippet}
		{#snippet actions()}
			<button
				type="button"
				onclick={() => { ar.active = !ar.active; }}
				class="min-h-8 rounded-md border border-line-2 px-3 text-xs font-medium text-ink-2 transition-colors hover:bg-surface-selected hover:text-ink-0"
				aria-pressed={ar.active}
			>{t(ar.active ? 'usage.autoRefreshOn' : 'usage.autoRefreshOff')}</button>
		{/snippet}
	</ResourceToolbar>

{#key visibleOwner}
	{#if error && data}<Alert tone="danger">{error} · {tl('table.lastSuccessfulRead')}</Alert>{/if}
		<!-- Observed utilization only; missing telemetry stays empty. -->
		<div class="grid grid-cols-1 sm:grid-cols-4 gap-3.5">
			{#each [
				{ label: t('usage.vcpuTrend', { range: trendData?.range ?? trendRange }),    unit: '%',     color: 'var(--color-accent)',      key: 'vcpu'    as const },
				{ label: t('usage.ramTrend', { range: trendData?.range ?? trendRange }),      unit: '%',     color: 'var(--color-accent-2)',    key: 'memory'  as const },
				{ label: t('usage.diskTrend', { range: trendData?.range ?? trendRange }), unit: '%', color: 'var(--color-warm)', key: 'storage' as const },
				{ label: t('usage.networkTrend', { range: trendData?.range ?? trendRange }), unit: 'KiB/s', color: 'var(--color-state-info)', key: 'network' as const },
			] as card}
				{@const rawSeries  = trendData?.[card.key]}
				{@const seriesData = rawSeries?.data ?? []}
				{@const displayUnit = card.unit}
				{@const hasData = Boolean(rawSeries?.available && (rawSeries.status === 'available' || rawSeries.status === 'partial') && seriesData.length > 0)}
				{@const current = hasData ? seriesData.at(-1)! : null}
				{@const min     = hasData ? Math.min(...seriesData) : null}
				{@const max     = hasData ? Math.max(...seriesData) : null}
				<div role="group" aria-label={card.label} class="bg-surface-base border border-line rounded-lg p-5 flex flex-col gap-2">
					<div class="flex items-baseline justify-between">
						<p class="text-xs uppercase tracking-wide text-[var(--color-ink-2)]">{card.label}</p>
						{#if current !== null}
							<span class="text-xl font-semibold tabular-nums text-[var(--color-ink-0)]">
								<AnimatedNumber value={current} format={(n) => n.toFixed(1)} /><span class="text-xs text-[var(--color-ink-2)] ml-0.5">{displayUnit}</span>
							</span>
						{/if}
					</div>
					<div class="min-h-[72px] flex items-center">
						{#if hasData}
							<Spark data={seriesData} color={card.color} height={72} class="w-full" />
						{:else if trendLoading}
							<LoadingState variant="section" label={t('usage.loadingTrend')} />
						{:else if trendError}
							<p class="text-xs text-state-danger-text">{t('overview.metricsFailed')}</p>
						{:else if rawSeries}
							<p class="text-xs text-ink-2">{telemetryStatus(rawSeries.status)}</p>
						{:else if trendData && !trendData.monitoring_available}
							<p class="text-xs italic text-ink-2">{t('usage.notConfigured')}</p>
						{:else}
							<p class="text-xs text-ink-2">{t('telemetry.noData')}</p>
						{/if}
					</div>
					{#if hasData && trendError}<p class="text-xs text-state-danger-text">{t('overview.metricsFailed')}</p>{/if}
					{#if hasData && rawSeries?.status === 'partial'}
						<p class="text-xs text-state-warning-text">{t('telemetry.partial')}</p>
					{/if}
					{#if hasData}
						<p class="text-xs tabular-nums text-[var(--color-ink-2)]">
							{t('usage.minMax', { min: min!.toFixed(1), max: max!.toFixed(1), unit: displayUnit })}
						</p>
					{/if}
				</div>
			{/each}
		</div>

		<!-- Top consumers table -->
		<div class="bg-surface-base border border-line rounded-lg p-5">
			<SectionHeader title={t('usage.topInstances')} meta={data ? `${data.range} · ${t('usage.count', { count: data.top_instances.length })}` : undefined} />
				<ObservationTable model={observationView0} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable embedded class="mt-4">{#snippet cards()}{#if !tableView.rows.length}{@render usageTableState()}{/if}{#each tableView.rows as inst, i (inst.id)}
					{@const cpuPct = usageValue(inst.cpu_pct, inst.cpu_status)}{@const ramPct = usageValue(inst.ram_pct, inst.ram_status)}
					<CompactResourceCard><div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">{instanceRanks.get(inst.id) ?? i + 1}. {inst.name}</h3><StatusChip status={inst.status} /></div>
						<p class="text-xs tabular-nums">vCPU: {inst.vcpus} · {cpuPct !== null ? `${cpuPct.toFixed(0)}%` : '—'}</p><p class="text-xs tabular-nums">RAM: {Math.round(inst.ram_mb / 1024)} GB · {ramPct !== null ? `${ramPct.toFixed(0)}%` : '—'}</p>
						{#snippet details()}<p class="text-xs font-mono">{inst.flavor_display_name ?? inst.flavor_name}</p>{#if isGpu(inst.flavor_name)}<Pill tone="accent">GPU</Pill>{/if}{@render usageTelemetry(inst.cpu_status, cpuPct !== null)}{@render usageTelemetry(inst.ram_status, ramPct !== null)}{/snippet}
					</CompactResourceCard>
				{/each}{/snippet}
				<div class="mt-4 overflow-x-auto">
					<table class="w-full text-xs">
						<thead>
							<tr class="border-b border-line">
								<TableColumnHeader view={tableView} columnKey="rank" />
								<TableColumnHeader view={tableView} columnKey="instance" />
								<TableColumnHeader view={tableView} columnKey="flavor" />
								<TableColumnHeader view={tableView} columnKey="cpu" />
								<TableColumnHeader view={tableView} columnKey="ram" />
								<TableColumnHeader view={tableView} columnKey="status" />
							</tr>
						</thead>
						<tbody class="motion-stagger">
							{#if !tableView.rows.length}<TablePlaceholderRow colspan={6}>{@render usageTableState()}</TablePlaceholderRow>{/if}
							{#each tableView.rows as inst, i (inst.id)}
								{@const cpuPct = usageValue(inst.cpu_pct, inst.cpu_status)}
								{@const ramPct = usageValue(inst.ram_pct, inst.ram_status)}
								<tr class="border-b border-line/50 hover:bg-surface-sunken/30 transition-colors">
									<td class="py-2.5 text-ink-2 font-mono">{instanceRanks.get(inst.id) ?? i + 1}</td>
									<td class="py-2.5">
										<div class="flex items-center gap-2">
											<span class="text-ink-0 font-medium truncate max-w-[140px]">{inst.name}</span>
											{#if isGpu(inst.flavor_name)}
												<Pill tone="accent">GPU</Pill>
											{/if}
										</div>
									</td>
									<td class="py-2.5 text-ink-2 font-mono">{inst.flavor_display_name ?? inst.flavor_name}</td>
									<td class="py-2.5 pr-4">
										<div class="flex items-center gap-2">
											<span class="tabular-nums text-ink-0 font-medium whitespace-nowrap">{inst.vcpus} vCPU</span>
											<span class="tabular-nums text-[var(--color-ink-2)] w-8 text-right shrink-0">
												{cpuPct !== null ? `${cpuPct.toFixed(0)}%` : '—'}
											</span>
											{#if cpuPct !== null}
												<div class="flex-1 min-w-[48px]">
													<QuotaBar label="" used={cpuPct} limit={100} size="xs" showValue={false} />
												</div>
											{/if}
										</div>
										{@render usageTelemetry(inst.cpu_status, cpuPct !== null)}
									</td>
									<td class="py-2.5 pr-4">
										<div class="flex items-center gap-2">
											<span class="tabular-nums text-ink-0 font-medium whitespace-nowrap">{Math.round(inst.ram_mb / 1024)} GB</span>
											<span class="tabular-nums text-[var(--color-ink-2)] w-8 text-right shrink-0">
												{ramPct !== null ? `${ramPct.toFixed(0)}%` : '—'}
											</span>
											{#if ramPct !== null}
												<div class="flex-1 min-w-[48px]">
													<QuotaBar label="" used={ramPct} limit={100} size="xs" showValue={false} />
												</div>
											{/if}
										</div>
										{@render usageTelemetry(inst.ram_status, ramPct !== null)}
									</td>
									<td class="py-2.5">
										<StatusChip status={inst.status} />
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				</ResponsiveTable>
{/snippet}
</ObservationTable>
		</div>
{/key}
	{/if}
</PageShell>
