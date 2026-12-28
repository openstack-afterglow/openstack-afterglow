<script lang="ts">
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tableT } from '$lib/i18n/ns/common';
	import { createObservationView, type ObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
	import { adminInventoryPath } from '$lib/api/adminInventoryScope';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import StatTile from '$lib/components/ui/StatTile.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import EmptyState from '$lib/components/ui/EmptyState.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import ToggleGroup from '$lib/components/ui/ToggleGroup.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import { t as usageT } from '$lib/i18n/ns/admin-chat-usage';
	import { t } from '$lib/i18n/ns/chat-studio';
	import RichText from '$lib/i18n/RichText.svelte';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import type { ChartDatum, ChartSpec } from '$lib/components/charts/types';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';

	import { usageChartWindow } from '$lib/utils/chatUsageChartWindow';
	interface SourceStat {
		source: string;
		tokens: number;
		raw_cost: number;
		request_count: number;
	}
	interface Overview {
		prompt_tokens: number;
		completion_tokens: number;
		total_tokens: number;
		credited_cost: number;
		raw_cost: number;
		request_count: number;
		unpriced_requests: number;
		active_users: number;
		conversation_count: number;
		by_source: SourceStat[];
	}
	interface ModelStat {
		model_name: string;
		prompt_tokens: number;
		completion_tokens: number;
		total_tokens: number;
		credited_cost: number;
		raw_cost: number;
		request_count: number;
		unpriced_requests: number;
	}
	interface MonthStat {
		month: string;
		ts: number;
		prompt_tokens: number;
		completion_tokens: number;
		total_tokens: number;
		credited_cost: number;
		raw_cost: number;
		request_count: number;
	}
	interface TimeStat {
		bucket: string;
		source: string;
		prompt_tokens: number;
		completion_tokens: number;
		total_tokens: number;
		credited_cost: number;
		request_count: number;
	}
	interface StatsResponse {
		range: string;
		project_id: string | null;
		overview: Overview;
		by_model: ModelStat[];
		monthly: MonthStat[];
		timeseries: TimeStat[];
	}

	const RANGES = [
		{ value: '30d', get label() { return t('adminStats.range30Days'); } },
		{ value: '90d', get label() { return t('adminStats.range90Days'); } },
		{ value: '1y', get label() { return t('adminStats.rangeYear'); } },
		{ value: 'all', get label() { return t('adminStats.rangeAll'); } }
	];

	interface StatsFailure { message: string; status: number | null; }
	function failure(cause: unknown, fallback: string): StatsFailure {
		return { message: cause instanceof Error ? cause.message : fallback,
			status: cause instanceof ApiError ? cause.status : null };
	}
	let authorityRevision = $state(0);
	let authorityKey = '';
	let disposed = false;
	const MODEL_PREVIEW = 10;

	let range = $state('30d');
	let selectedModel = $state('');
	let chartRevision = $state(0);
	let chartBucket = $state('hour');
	let data = $state<StatsResponse | null>(null);
	let timeSeries = $state<TimeStat[]>([]);
	let loading = $state(false);
	let loadingTimeSeries = $state(false);
	let timeSeriesError = $state<StatsFailure | null>(null);
	let error = $state<StatsFailure | null>(null);
	let showAllModels = $state(false);

	let loadGeneration = 0;
	let timeSeriesGeneration = 0;
	const fmtInt = (n: number) => (n ?? 0).toLocaleString(intlLocale());
	const fmtCredit = (n: number) => (n ?? 0).toLocaleString(intlLocale(), { maximumFractionDigits: 2 });
	const fmtUsd = (n: number) => `$${(n ?? 0).toFixed(4)}`;
	const CHART_BUCKETS = [
		{ value: '5m', get label() { return t('adminStats.bucket5Minutes'); } },
		{ value: '15m', get label() { return t('adminStats.bucket15Minutes'); } },
		{ value: 'hour', get label() { return t('adminStats.bucketHour'); } },
		{ value: 'day', get label() { return t('adminStats.bucketDay'); } },
		{ value: 'month', get label() { return t('adminStats.bucketMonth'); } }
	];
	const chartGranularityLabel = $derived(CHART_BUCKETS.find((item) => item.value === chartBucket)?.label ?? t('adminStats.bucketHour'));
	const fmtChartBucket = (bucket: string) => {
		if (chartBucket === 'month') return bucket;
		if (chartBucket === 'day') return bucket.slice(5);
		return `${bucket.slice(5, 10)} ${bucket.slice(11, 16)}`;
	};
	const chartWindowLabel = $derived(usageChartWindow(chartBucket)?.label ?? null);

	function reset() {
		++loadGeneration;
		++timeSeriesGeneration;
		data = null;
		selectedModel = '';
		showAllModels = false;
		timeSeries = [];
		error = null;
		timeSeriesError = null;
		loading = false;
		loadingTimeSeries = false;
	}
	function authorityChanged() {
		const state = get(auth);
		const next = JSON.stringify([state.sessionId, state.userId, state.identityDomainId, state.domainId,
			state.projectId, !!state.token, state.isSystemAdmin, get(authReady), get(projectSwitching),
			get(logoutInProgress), get(adminInventoryScope)]);
		if (next === authorityKey) return;
		authorityKey = next;
		reset();
		++authorityRevision;
	}
	const unsubscribers = [auth.subscribe(authorityChanged), authReady.subscribe(authorityChanged),
		projectSwitching.subscribe(authorityChanged), logoutInProgress.subscribe(authorityChanged),
		adminInventoryScope.subscribe(authorityChanged)];
	onDestroy(() => { disposed = true; reset(); for (const unsubscribe of unsubscribers) unsubscribe(); });
	function capture() {
		const state = get(auth);
		if (disposed || !state.token || !state.userId || !state.isSystemAdmin || !get(authReady)
			|| get(projectSwitching) || get(logoutInProgress)) return null;
		const revision = authorityRevision;
		const generation = loadGeneration;
		const scope = get(adminInventoryScope);
		return { token: state.token, projectId: state.projectId ?? undefined, scope,
			current: () => !disposed && revision === authorityRevision && generation === loadGeneration };
	}
	function changeRange(value: string) {
		if (value === range) return;
		reset();
		range = value;
		++authorityRevision;
	}
	function changeChart(kind: 'bucket' | 'model', value: string) {
		++timeSeriesGeneration;
		timeSeries = [];
		timeSeriesError = null;
		if (kind === 'bucket') chartBucket = value;
		else selectedModel = value;
		++chartRevision;
	}
	async function load() {
		const owner = capture();
		if (!owner) return;
		loading = true;
		error = null;
		try {
			const qs = new URLSearchParams({ range, user_limit: '0', bucket: chartBucket });
			const res = await api.get<StatsResponse>(adminInventoryPath(`/api/v1/chat/admin/stats?${qs}`, owner.scope), owner.token, owner.projectId);
			if (!owner.current()) return;
			data = res;
		} catch (e) {
			if (owner.current()) error = failure(e, t('adminStats.loadFailed'));
		} finally {
			if (owner.current()) loading = false;
		}
	}
	async function loadTimeSeries() {
		const owner = capture();
		if (!owner) return;
		const generation = ++timeSeriesGeneration;
		const current = () => owner.current() && generation === timeSeriesGeneration;
		timeSeries = [];
		loadingTimeSeries = true;
		timeSeriesError = null;
		try {
			const qs = new URLSearchParams({ range, bucket: chartBucket });
			if (selectedModel) qs.set('model_name', selectedModel);
			const res = await api.get<{ series: TimeStat[] }>(
				adminInventoryPath(`/api/v1/chat/admin/stats/timeseries?${qs}`, owner.scope), owner.token, owner.projectId);
			if (current()) timeSeries = res.series ?? [];
		} catch (e) {
			if (current()) timeSeriesError = failure(e, t('adminStats.timeSeriesLoadFailed'));
		} finally {
			if (current()) loadingTimeSeries = false;
		}
	}
	$effect(() => {
		void authorityRevision;
		void range;
		untrack(() => { void load(); });
	});
	$effect(() => {
		void authorityRevision;
		void chartRevision;
		void range;
		void chartBucket;
		void selectedModel;
		untrack(() => { void loadTimeSeries(); });
	});

	function aggregateSeries(rows: TimeStat[]): Map<string, ChartDatum> {
		const buckets = new Map<string, ChartDatum>();
		for (const row of rows) {
			const current = buckets.get(row.bucket) ?? { bucket: row.bucket, prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 };
			for (const key of ['prompt_tokens', 'completion_tokens', 'total_tokens'] as const) {
				const value = row[key];
				const previous = current[key];
				current[key] = typeof value !== 'number' || !Number.isFinite(value) || previous === null
					? null
					: Number(previous) + value;
			}
			buckets.set(row.bucket, current);
		}
		return buckets;
	}

	function formatBucket(date: Date): string {
		const iso = date.toISOString();
		if (chartBucket === 'month') return iso.slice(0, 7);
		if (chartBucket === 'day') return iso.slice(0, 10);
		const minute = chartBucket === '5m' || chartBucket === '15m' ? iso.slice(14, 16) : '00';
		return `${iso.slice(0, 10)} ${iso.slice(11, 13)}:${minute}:00`;
	}

	function advanceBucket(date: Date): void {
		if (chartBucket === 'month') date.setUTCMonth(date.getUTCMonth() + 1);
		else if (chartBucket === 'day') date.setUTCDate(date.getUTCDate() + 1);
		else if (chartBucket === '5m') date.setUTCMinutes(date.getUTCMinutes() + 5);
		else if (chartBucket === '15m') date.setUTCMinutes(date.getUTCMinutes() + 15);
		else date.setUTCHours(date.getUTCHours() + 1);
	}

	function floorBucket(date: Date): Date {
		const floored = new Date(date);
		floored.setUTCSeconds(0, 0);
		if (chartBucket === 'month') {
			floored.setUTCDate(1);
			floored.setUTCHours(0, 0, 0, 0);
		} else if (chartBucket === 'day') {
			floored.setUTCHours(0, 0, 0, 0);
		} else if (chartBucket === 'hour') {
			floored.setUTCMinutes(0);
		} else {
			const interval = chartBucket === '5m' ? 5 : 15;
			floored.setUTCMinutes(Math.floor(floored.getUTCMinutes() / interval) * interval);
		}
		return floored;
	}

	function chartStart(now: Date, rows: TimeStat[]): Date {
		const window = usageChartWindow(chartBucket);
		if (window) return floorBucket(new Date(now.getTime() - window.milliseconds));
		if (chartBucket !== 'month') return floorBucket(now);
		if (range === 'all') {
			const oldest = rows
				.map((row) => row.bucket)
				.filter((bucket) => /^\d{4}-\d{2}$/.test(bucket))
				.sort()[0];
			if (oldest) return floorBucket(new Date(`${oldest}-01T00:00:00.000Z`));
		}
		const days = range === '1y' ? 365 : range === '90d' ? 90 : 30;
		return floorBucket(new Date(now.getTime() - days * 24 * 60 * 60 * 1000));
	}

	function filledSeries(rows: TimeStat[]): ChartDatum[] {
		const aggregate = aggregateSeries(rows);
		const end = floorBucket(new Date());
		const points: ChartDatum[] = [];
		for (const cursor = chartStart(end, rows); cursor <= end; advanceBucket(cursor)) {
			const bucket = formatBucket(cursor);
			const point = aggregate.get(bucket);
			points.push({
				bucket,
				prompt_tokens: point?.prompt_tokens ?? null,
				completion_tokens: point?.completion_tokens ?? null,
				total_tokens: point?.total_tokens ?? null,
			});
		}
		return points;
	}

	const overview = $derived(data?.overview);
	const models = $derived(data?.by_model ?? []);
	const modelRows: ModelStat[] = $derived.by(() => (showAllModels || observationView0.search || Object.keys(observationView0.view.filters).length ? models : models.slice(0, MODEL_PREVIEW)));
	const chartPoints = $derived(filledSeries(timeSeries));
	const maxHourlyTokens = $derived(Math.max(1, ...chartPoints.map((point) => typeof point.total_tokens === 'number' && Number.isFinite(point.total_tokens) ? point.total_tokens : 0)));
	const tokenChart: ChartSpec = $derived({
		kind: 'bar',
		data: chartPoints.map((point) => ({ ...point, bucket: fmtChartBucket(String(point.bucket)) })),
		xKey: 'bucket',
		series: [
			{ key: 'prompt_tokens', label: t('adminStats.inputTokens'), color: 'var(--color-accent)' },
			{ key: 'completion_tokens', label: t('adminStats.outputTokens'), color: 'var(--color-accent-2)' },
		],
		stacked: true,
		orientation: 'vertical',
		formatCategory: shortAxisLabel,
		domain: [0, maxHourlyTokens],
		formatValue: fmtInt,
	});
	/** Hourly axes show the time of day and only the date at midnight, so 48 labels neither collide nor truncate. */
	function shortAxisLabel(value: string, context: 'axis' | 'detail'): string {
		if (context === 'detail' || chartBucket === 'day' || chartBucket === 'month') return value;
		const [date, time] = value.split(' ');
		return !time ? value : time.startsWith('00:00') ? date : time;
	}
	const maxModelTokens = $derived(Math.max(1, ...models.map((m) => m.total_tokens)));
	const hasData = $derived((overview?.request_count ?? 0) > 0);

	const cardCls = 'rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-base)]';

	const observationView0: ObservationView<ModelStat> = createObservationView(() => modelRows, () => [
		{ key: 'model', label: t('adminStats.model'), value: row => row.model_name },
		{ key: 'tokens', label: t('adminStats.totalTokens'), value: row => row.total_tokens },
		{ key: 'requests', label: t('adminStats.requests'), value: row => row.request_count },
		{ key: 'credit', label: t('adminStats.credits'), value: row => row.credited_cost }
	]);
</script>

{#snippet failureNotice(problem: StatsFailure, retry: () => void)}
	<Alert tone={problem.status === 403 ? 'warning' : 'danger'}>
		<div class="grid min-w-0 gap-2" data-testid="lumen-stats-failure" data-status={problem.status}>
			<h2 class="font-semibold">{usageT(problem.status === 403 ? 'stats.deniedTitle' : 'stats.unavailableTitle')}</h2>
			<p>{usageT(problem.status === 403 ? 'stats.deniedHelp' : 'stats.unavailableHelp')}</p>
			{#if problem.status === 403}
				<p>{usageT('stats.requiredAction', { action: 'system:admin' })}</p>
				<p>{usageT('stats.scopeRecovery')}</p>
			{/if}
			<details>
				<summary class="cursor-pointer py-2">{usageT('stats.details')}</summary>
				<pre class="max-h-64 overflow-auto whitespace-pre-wrap break-all text-xs">{problem.status ? `HTTP ${problem.status}\n` : ''}{problem.message}</pre>
			</details>
			<div><Button variant="secondary" onclick={retry} disabled={loading || loadingTimeSeries}>{usageT('stats.refresh')}</Button></div>
		</div>
	</Alert>
{/snippet}

{#snippet modelState(filtered: boolean)}
	{#if error}
		{@render failureNotice(error, () => { void load(); void loadTimeSeries(); })}
	{:else if loading && models.length === 0}
		<LoadingState variant="surface" label={t('adminStats.loading')} />
	{:else}
		{#if timeSeriesError && (!overview || !hasData)}
			{@render failureNotice(timeSeriesError, () => { void loadTimeSeries(); })}
		{:else if !loading && data && !hasData && !timeSeriesError}
			<EmptyState headline={t('adminStats.emptyTitle')} description={t('adminStats.emptyDescription')} class="[&_.motion-enter]:animate-none" />
		{/if}
		{#if models.length === 0 && overview}
			<EmptyState headline={t('adminStats.modelEmpty')} class="py-4 [&_.motion-enter]:animate-none" />
		{:else if filtered && models.length}
			<p class="text-sm text-ink-2" role="status">{tableT('table.noMatches')}</p>
		{/if}
	{/if}
{/snippet}

<PageShell>
	<PageHeader
		breadcrumb={t('adminStats.breadcrumb')}
		title={t('adminStats.title')}
		subtitle={t('adminStats.subtitle')}
	/>

	<!-- 필터 -->
	<div class="mb-6 flex flex-wrap items-center gap-3">
		<ToggleGroup value={range} options={RANGES} onchange={changeRange} ariaLabel={usageT('periodLabel')} />
		{#if loading && data}<LoadingState variant="inline" label={t('adminStats.loading')} class="text-xs text-ink-2" />{/if}
	</div>
	<p class="mb-4 break-all text-sm text-ink-2" data-testid="lumen-stats-scope">
		{usageT('stats.workingProject', { id: $auth.projectId ?? '—' })} ·
		{#if $adminInventoryScope.domainId}{usageT('stats.scopeDomain', { id: $adminInventoryScope.domainId })}{:else}{usageT('stats.scopeAllDomains')}{/if} ·
		{#if $adminInventoryScope.projectId}{usageT('stats.scopeProject', { id: $adminInventoryScope.projectId })}{:else}{usageT('stats.scopeAllProjects')}{/if}
	</p>

	{#if overview && !error}
		{#if hasData}
		<!-- KPI 카드 -->
		<div class="mb-8 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
			<StatTile label={t('adminStats.inputTokens')} value={fmtInt(overview.prompt_tokens)} accent="neutral" compact />
			<StatTile label={t('adminStats.outputTokens')} value={fmtInt(overview.completion_tokens)} accent="neutral" compact />
			<StatTile label={t('adminStats.totalRequests')} value={fmtInt(overview.request_count)} accent="neutral" compact />
			<StatTile label={t('adminStats.activeUsers')} value={fmtInt(overview.active_users)} accent="neutral" compact />
			<StatTile label={t('adminStats.deductedCredits')} value={fmtCredit(overview.credited_cost)} accent="neutral" compact />
			<StatTile label={t('adminStats.costUsd')} value={fmtUsd(overview.raw_cost)} accent="neutral" compact />
			<StatTile label={t('adminStats.unpricedBilling')} value={fmtInt(overview.unpriced_requests)} accent="rose" compact />
		</div>

		<section class="{cardCls} mb-8 p-5">
			<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
				<div>
					<h3 class="text-sm font-semibold text-[var(--color-ink-1)]">{t('adminStats.chartTitle', { granularity: chartGranularityLabel })}</h3>
					<p class="mt-1 text-xs text-[var(--color-ink-2)]">
						{selectedModel
							? t('adminStats.chartModelUsage', { model: selectedModel, granularity: chartGranularityLabel, hasWindow: chartWindowLabel ? 'yes' : 'no', window: chartWindowLabel ?? '' })
							: t('adminStats.chartAllUsage', { granularity: chartGranularityLabel, hasWindow: chartWindowLabel ? 'yes' : 'no', window: chartWindowLabel ?? '' })}
					</p>
				</div>
				<div class="flex flex-wrap gap-2">
					<SelectInput value={chartBucket} onchange={(event) => changeChart('bucket', (event.currentTarget as HTMLSelectElement).value)} ariaLabel={t('adminStats.selectBucket')}>
						{#each CHART_BUCKETS as bucket (bucket.value)}
							<option value={bucket.value}>{bucket.label}</option>
						{/each}
					</SelectInput>
					<SelectInput value={selectedModel} onchange={(event) => changeChart('model', (event.currentTarget as HTMLSelectElement).value)} ariaLabel={t('adminStats.selectModel')}>
						<option value="">{t('adminStats.allModels')}</option>
						{#each models as model (model.model_name)}
							<option value={model.model_name}>{model.model_name}</option>
						{/each}
					</SelectInput>
				</div>
			</div>
			{#if loadingTimeSeries}
				<LoadingState variant="section" label={t('adminStats.chartLoading', { granularity: chartGranularityLabel })} class="text-sm text-ink-2" />
			{:else if timeSeriesError}
				{@render failureNotice(timeSeriesError, () => { void loadTimeSeries(); })}
			{:else if timeSeries.length === 0}
				<EmptyState headline={t('adminStats.chartEmpty', { granularity: chartGranularityLabel })} class="py-4 [&_.motion-enter]:animate-none" />
			{:else}
				<BklitChart spec={tokenChart} height={192} label={t('adminStats.chartTitle', { granularity: chartGranularityLabel })} />
				{#if chartBucket === 'month'}
					<div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2 tabular-nums">
						{#each chartPoints as point (point.bucket)}
							<span>{point.bucket}: {typeof point.total_tokens === 'number' ? fmtInt(point.total_tokens) : '—'}</span>
						{/each}
					</div>
				{/if}
				<div class="mt-4 flex items-center gap-4 text-xs text-[var(--color-ink-2)]">
					<span class="flex items-center gap-1.5">
						<span class="inline-block h-2 w-2 rounded-full bg-[var(--color-accent)]"></span>{t('adminStats.inputTokens')}
					</span>
					<span class="flex items-center gap-1.5">
						<span class="inline-block h-2 w-2 rounded-full bg-[var(--color-accent-2)]"></span>{t('adminStats.outputTokens')}
					</span>
				</div>
			{/if}
		</section>


		{/if}
	{/if}
		<!-- 모델별 -->
		<section class="mb-8">
			<h3 class="mb-3 text-sm font-semibold text-[var(--color-ink-1)]">{t('adminStats.modelUsage')}</h3>
			<ObservationTable model={observationView0} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
					{#snippet cards()}
						{@render modelState(tableView.rows.length === 0)}
						{#each tableView.rows as m (m.model_name)}<CompactResourceCard><p class="font-medium">{m.model_name}</p><dl class="grid grid-cols-2 gap-2 tabular-nums"><div><dt>{t('adminStats.totalTokens')}</dt><dd>{fmtInt(m.total_tokens)}</dd></div><div><dt>{t('adminStats.credits')}</dt><dd>{fmtCredit(m.credited_cost)}</dd></div></dl>{#snippet details()}<dl class="grid grid-cols-2 gap-2 tabular-nums"><div><dt>{t('adminStats.input')}</dt><dd>{fmtInt(m.prompt_tokens)}</dd></div><div><dt>{t('adminStats.output')}</dt><dd>{fmtInt(m.completion_tokens)}</dd></div><div><dt>{t('adminStats.requests')}</dt><dd>{fmtInt(m.request_count)}</dd></div><div><dt>{t('adminStats.cost')}</dt><dd>{fmtUsd(m.raw_cost)}</dd></div><div><dt>{t('adminStats.unpriced')}</dt><dd>{fmtInt(m.unpriced_requests)}</dd></div></dl><div role="meter" aria-label={t('adminStats.modelShareLabel', { model: m.model_name })} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round((m.total_tokens / maxModelTokens) * 100)} aria-valuetext={t('adminStats.tokenCount', { count: fmtInt(m.total_tokens) })}><BklitChart spec={{ kind: 'gauge', value: (m.total_tokens / maxModelTokens) * 100, color: 'var(--color-accent)', track: 'var(--color-surface-sunken)' }} height={6} decorative /></div>{/snippet}</CompactResourceCard>{/each}
					{/snippet}
				<TableShell>
					<table>
						<thead>
							<tr class="text-xs uppercase tracking-wide">
								<TableColumnHeader view={tableView} columnKey="model" />
								<TableColumnHeader view={tableView} columnKey="tokens" />
								<TableColumnHeader view={tableView} columnKey="requests" />
								<TableColumnHeader view={tableView} columnKey="credit" />
							</tr>
						</thead>
						<tbody>
							{#if error || (timeSeriesError && (!overview || !hasData)) || (data && !hasData) || ((loading || data) && tableView.rows.length === 0)}
								<TablePlaceholderRow colspan={4}>{@render modelState(tableView.rows.length === 0)}</TablePlaceholderRow>
							{/if}
							{#each tableView.rows as m (m.model_name)}
								<tr in:rowEnter out:rowExit use:rowChanged={m}>
									<td class="min-w-28 max-w-[12rem] whitespace-normal break-words text-sm text-[var(--color-ink-1)]">
										<span class="font-medium">{m.model_name}</span>
										<div class="mt-1.5 w-28">
											<div role="meter" aria-label={t('adminStats.modelShareLabel', { model: m.model_name })} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round((m.total_tokens / maxModelTokens) * 100)} aria-valuetext={t('adminStats.tokenCount', { count: fmtInt(m.total_tokens) })}>
											<BklitChart spec={{ kind: 'gauge', value: (m.total_tokens / maxModelTokens) * 100, color: 'var(--color-accent)', track: 'var(--color-surface-sunken)' }} height={6} decorative />
										</div>
										</div>
									</td>
									<td class="text-right text-sm tabular-nums">
										<span class="block font-medium text-[var(--color-ink-1)]">{fmtInt(m.total_tokens)}</span>
										<p class="ml-auto max-w-[10rem] whitespace-normal text-xs text-[var(--color-ink-3)]">{t('adminUserStats.tokenSplit', { input: fmtInt(m.prompt_tokens), output: fmtInt(m.completion_tokens) })}</p>
									</td>
									<td class="text-right text-sm text-[var(--color-ink-2)]">{fmtInt(m.request_count)}</td>
									<td class="text-right text-sm tabular-nums text-[var(--color-ink-2)]">
										{fmtCredit(m.credited_cost)}
										<p class="text-xs text-[var(--color-ink-3)]">{fmtUsd(m.raw_cost)}</p>
										{#if m.unpriced_requests > 0}<p class="text-xs text-[var(--color-state-warning)]">{t('adminStats.unpriced')} {fmtInt(m.unpriced_requests)}</p>{/if}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</TableShell>
				</ResponsiveTable>
{/snippet}
</ObservationTable>
			{#if models.length > MODEL_PREVIEW && !observationView0.search && !Object.keys(observationView0.view.filters).length}
				<div class="mt-3 flex justify-center">
					<Button variant="secondary" size="sm" ariaExpanded={showAllModels} onclick={() => (showAllModels = !showAllModels)}>
						{showAllModels ? t('adminStats.showTopModels', { count: MODEL_PREVIEW }) : t('adminStats.showAllModels', { count: models.length })}
					</Button>
				</div>
			{/if}
		</section>
</PageShell>
