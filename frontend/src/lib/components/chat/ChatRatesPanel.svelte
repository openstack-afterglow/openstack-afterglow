<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import type { ChartSpec } from '$lib/components/charts/types';
	import Alert from '$lib/components/ui/Alert.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import ToggleGroup from '$lib/components/ui/ToggleGroup.svelte';
	import UsageBar from '$lib/components/ui/UsageBar.svelte';
	import { api } from '$lib/api/client';
	import {
		formatLimitTime,
		limitLabel,
		limitPercent,
		limitRemaining,
		parseUsageRates,
		providerObservationStale,
		ratesPath,
		ratesRouteMissing,
		type ModelRate,
		type ProviderQuota,
		type RateBucket,
		type RateCounters,
		type RateWindow,
		type UsageLimit,
		type UsageRates
	} from '$lib/api/chatLimits';
	import { domainViewDenied, usagePath, type KeyUsage, type UsageView } from '$lib/api/chatUsage';
	import { t } from '$lib/i18n/ns/chat-limits';
	import { t as settingsT } from '$lib/i18n/ns/chat-settings';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { tableDesktop } from '$lib/utils/tableBreakpoint';
	import { createTableView, type TableColumn, type TableViewState } from '$lib/utils/tableView.svelte';

	interface Props {
		view?: UsageView;
		/** Lumen refused the domain view; the owner falls back to the personal view. */
		ondenied?: () => void;
		/** This Lumen has no rates route; the owner removes the view. */
		onmissing?: () => void;
	}
	let { view = 'self', ondenied, onmissing }: Props = $props();

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	let range = $state<RateWindow>('hour');
	let apiKeyId = $state('');
	let model = $state('');
	let rates = $state.raw<UsageRates | null>(null);
	let loading = $state(true);
	let failed = $state(false);
	/** Server time of the last answer plus the local time since, so ages stay right after a failed refresh. */
	let clock = $state(0);
	let receivedAt = 0;
	let ratesPathShown = '';
	let generation = 0;
	let knownModels = $state.raw<string[]>([]);
	let knownKeys = $state.raw<Map<string, string>>(new Map());

	const path = $derived(ratesPath(range, view, { apiKeyId, model }));

	async function load() {
		const requested = path;
		const current = ++generation;
		if (!token) return;
		loading = true;
		try {
			const next = parseUsageRates(await api.get<unknown>(requested, token, projectId, { refresh: true }));
			if (current !== generation) return;
			rates = next;
			ratesPathShown = requested;
			receivedAt = Date.now();
			failed = false;
			knownModels = [...new Set([...knownModels, ...next.models.map((row) => row.model)])].sort();
			rememberKeys(next.limits.flatMap((entry) => entry.api_key_id === null ? [] : [[entry.api_key_id, entry.label]]));
		} catch (cause) {
			if (current !== generation) return;
			// A 404 for one filtered key or model says nothing about the route.
			if (ratesRouteMissing(cause) && !apiKeyId && !model) onmissing?.();
			else if (view === 'domain' && domainViewDenied(cause)) ondenied?.();
			failed = true;
			// Never leave the previous filter's numbers under the new filter.
			if (ratesPathShown !== requested) rates = null;
		} finally {
			if (current === generation) {
				loading = false;
				if (rates) clock = Date.parse(rates.generated_at) + Date.now() - receivedAt;
			}
		}
	}

	function rememberKeys(entries: readonly (readonly [number, string | null])[]) {
		const next = new Map(knownKeys);
		for (const [id, label] of entries) {
			const key = String(id);
			if (label || !next.has(key)) next.set(key, label || settingsT('usage.keyFallback', { id }));
		}
		knownKeys = next;
	}

	/** Keys for the filter; without them the view still works unfiltered. */
	async function loadKeys() {
		try {
			const result = await api.get<{ keys: KeyUsage[] }>(usagePath('/api/v1/chat/usage/keys?range=30d', view), token, projectId);
			rememberKeys(result.keys.map((key) => [key.api_key_id, key.name || key.key_prefix]));
		} catch {
			// The limits in the rates answer still name the caller's own keys.
		}
	}

	$effect(() => {
		void path; void token; void projectId;
		untrack(() => { void load(); });
	});
	$effect(() => {
		if (token) untrack(() => { void loadKeys(); });
	});
	onDestroy(() => { ++generation; });

	// This panel is mounted only while the view is open; the shared timer also stops for a hidden page.
	const refresh = createAutoRefresh(load, { storageKey: 'lumen-rates', intervalOptions: [15, 30, 60], invokeOnMount: false });

	const windows = $derived((['hour', 'day', 'month'] as const).map((value) => ({ value, label: t(`window.${value}`) })));

	function number(value: number | null | undefined): string {
		return typeof value === 'number' && Number.isFinite(value) ? new Intl.NumberFormat(intlLocale()).format(value) : '—';
	}
	function credits(value: number): string {
		return t('limits.credits', { value: new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 2 }).format(value) });
	}

	const periods = ['minute', 'hour', 'day'] as const;
	const metrics = $derived<{ key: keyof RateCounters; label: string }[]>([
		{ key: 'requests', label: t('metric.requests') },
		{ key: 'limited', label: t('metric.limited') },
		{ key: 'errors', label: t('metric.errors') },
		{ key: 'input_tokens', label: t('metric.input') },
		{ key: 'cached_input_tokens', label: t('metric.cached') },
		{ key: 'output_tokens', label: t('metric.output') }
	]);

	const outcomes = $derived([
		{ key: 'success', label: t('outcome.success'), color: 'var(--color-chart-2)' },
		{ key: 'lumen_limited', label: t('outcome.lumen'), color: 'var(--color-chart-4)' },
		{ key: 'provider_limited', label: t('outcome.provider'), color: 'var(--color-chart-5)' },
		{ key: 'errors', label: t('metric.errors'), color: 'var(--color-chart-3)' }
	] as const);
	const totals = $derived(new Map(outcomes.map(({ key }) => [key, (rates?.series ?? []).reduce((sum, row) => sum + row[key], 0)])));
	const activeBuckets = $derived((rates?.series ?? []).filter((row) => row.requests > 0).reverse());

	function bucketLabel(start: string, context: 'axis' | 'detail'): string {
		if (context === 'detail') return formatLimitTime(start);
		return new Date(start).toLocaleString(intlLocale(), rates?.bucket === 'day'
			? { month: 'numeric', day: 'numeric' }
			: { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
	}
	const chart = $derived<ChartSpec>({
		kind: 'bar',
		data: (rates?.series ?? []).map((row) => ({
			start: row.start, success: row.success, lumen_limited: row.lumen_limited, provider_limited: row.provider_limited, errors: row.errors
		})),
		xKey: 'start',
		series: outcomes.map((outcome) => ({ ...outcome })),
		stacked: true,
		domain: [0, Math.max(1, ...(rates?.series ?? []).map((row) => row.success + row.lumen_limited + row.provider_limited + row.errors))],
		formatValue: number,
		formatCategory: bucketLabel
	});

	const countColumns = $derived([
		{ key: 'requests', label: t('metric.requests') },
		{ key: 'limited', label: t('metric.limited') },
		{ key: 'errors', label: t('metric.errors') },
		{ key: 'input_tokens', label: t('metric.input') },
		{ key: 'output_tokens', label: t('metric.output') }
	] as const);
	const filterColumns = $derived<TableColumn<ModelRate>[]>([
		{
			key: 'model', label: t('filter.model'), value: (row) => row.model, filterMode: 'single',
			filterOptions: () => knownModels.map((name) => ({ value: name, label: name, count: null })),
			filterSelection: () => model ? [model] : null,
			onFilterChange: (values) => { model = values?.[0] ?? ''; }
		},
		{
			key: 'api_key', label: t('filter.apiKey'), value: () => apiKeyId, sortable: false, filterMode: 'single',
			filterOptions: () => [...knownKeys].map(([value, label]) => ({ value, label, count: null })),
			filterSelection: () => apiKeyId ? [apiKeyId] : null,
			onFilterChange: (values) => { apiKeyId = values?.[0] ?? ''; }
		}
	]);
	const tableState = $state<TableViewState>({ sort: { key: 'requests', direction: 'desc' }, filters: {} });
	const modelRows = () => rates?.models ?? [];
	const modelView = createTableView<ModelRate>({
		rows: modelRows,
		columns: () => [...filterColumns, ...countColumns.map(({ key, label }) => ({ key, label, value: (row: ModelRate) => row[key], filterable: false }))],
		locale: intlLocale,
		state: tableState
	});
	// Desktop headers own sorting, so the control row keeps only the server filters there.
	const filterView = createTableView<ModelRate>({
		rows: modelRows,
		columns: () => filterColumns.map((column) => ({ ...column, sortable: false })),
		locale: intlLocale
	});

	const limits = $derived([...(rates?.limits ?? [])].sort((a, b) => Number(b.blocked) - Number(a.blocked)));
	const blocked = $derived(limits.filter((entry) => entry.blocked));
	function limitName(entry: UsageLimit): string {
		if (entry.api_key_id === null) return limitLabel(entry.kind);
		return `${limitLabel(entry.kind)} · ${entry.label || knownKeys.get(String(entry.api_key_id)) || settingsT('usage.keyFallback', { id: entry.api_key_id })}`;
	}

	const quotaColumns = $derived([
		{ key: 'requests', label: t('provider.requests') },
		{ key: 'input_tokens', label: t('metric.input') },
		{ key: 'output_tokens', label: t('metric.output') },
		{ key: 'tokens', label: t('provider.tokens') }
	] as const);
	function quotaReset(quota: ProviderQuota): string {
		if (!quota.resets_at) return '';
		const time = new Date(quota.resets_at).toLocaleTimeString(intlLocale(), { timeStyle: 'medium' });
		return t(Date.parse(quota.resets_at) <= clock ? 'provider.resetPassed' : 'provider.resetsAt', { time });
	}
</script>

{#snippet bucketCounts(row: RateBucket)}
	{#each outcomes as outcome (outcome.key)}<td class="text-right tabular-nums">{number(row[outcome.key])}</td>{/each}
	<td class="text-right tabular-nums">{number(row.input_tokens)}</td>
	<td class="text-right tabular-nums">{number(row.cached_input_tokens)}</td>
	<td class="text-right tabular-nums">{number(row.output_tokens)}</td>
{/snippet}

<div class="space-y-4">
	<div class="flex flex-wrap items-center justify-between gap-3">
		<ToggleGroup value={range} options={windows} ariaLabel={t('window.label')} onchange={(value) => { range = value as RateWindow; }} />
		<AutoRefreshControl
			bind:active={refresh.active}
			bind:intervalSeconds={refresh.intervalSeconds}
			intervalOptions={refresh.intervalOptions}
			refreshing={loading}
			onManualRefresh={() => { void refresh.refresh(); }}
		/>
	</div>
	<TableControls view={tableDesktop.current ? filterView : modelView} persistent />

	{#if !rates}
		{#if loading}<LoadingState label={t('loading')} />{:else if failed}<Alert>{t('loadFailed')}</Alert>{/if}
	{:else}
		{#if failed}
			<Alert tone="warning">{t('refreshFailed', { time: formatLimitTime(rates.generated_at) })}</Alert>
		{:else}
			<p class="text-xs text-ink-2">{t('updatedAt', { time: formatLimitTime(rates.generated_at) })}</p>
		{/if}
		{#each blocked as entry (`${entry.kind}:${entry.api_key_id}`)}
			<Alert title={limitName(entry)}>
				{t('limits.blocked')}{#if entry.resets_at}<span>{' · '}{t('chat.resets', { time: formatLimitTime(entry.resets_at) })}</span>{/if}
			</Alert>
		{/each}

		<section aria-labelledby="lumen-rates-current">
			<h3 id="lumen-rates-current" class="mb-2 text-xs font-semibold text-ink-2">{t('current.title')}</h3>
			<ResponsiveTable embedded>
				{#snippet cards()}
					{#each periods as period (period)}
						<CompactResourceCard>
							<strong class="text-sm font-medium">{t(`window.${period}`)}</strong>
							<dl>
								{#each metrics as metric (metric.key)}<div><dt>{metric.label}</dt><dd class="tabular-nums">{number(rates!.current[period][metric.key])}</dd></div>{/each}
							</dl>
						</CompactResourceCard>
					{/each}
				{/snippet}
				{#snippet children()}
					<TableShell>
						<table>
							<caption class="sr-only">{t('current.title')}</caption>
							<thead><tr><th scope="col">{t('metric.period')}</th>{#each metrics as metric (metric.key)}<th scope="col" class="text-right">{metric.label}</th>{/each}</tr></thead>
							<tbody>
								{#each periods as period (period)}
									<tr><th scope="row">{t(`window.${period}`)}</th>{#each metrics as metric (metric.key)}<td class="text-right tabular-nums">{number(rates!.current[period][metric.key])}</td>{/each}</tr>
								{/each}
							</tbody>
						</table>
					</TableShell>
				{/snippet}
			</ResponsiveTable>
		</section>

		<section class="border-t border-line pt-4" aria-labelledby="lumen-rates-peak">
			<h3 id="lumen-rates-peak" class="mb-2 text-xs font-semibold text-ink-2">{t('peak.title')}</h3>
			<dl class="flex flex-wrap gap-x-8 gap-y-2">
				<div><dt class="text-xs text-ink-2">{t('peak.rpm')}</dt><dd class="text-sm font-semibold tabular-nums text-ink-1">{number(rates.peak.rpm)}</dd></div>
				<div><dt class="text-xs text-ink-2">{t('peak.tpm')}</dt><dd class="text-sm font-semibold tabular-nums text-ink-1">{number(rates.peak.tpm)}</dd></div>
			</dl>
			{#if rates.peak.at}<p class="mt-1 text-xs text-ink-2">{t('peak.at', { time: formatLimitTime(rates.peak.at) })}</p>{/if}
		</section>

		<section class="border-t border-line pt-4" aria-labelledby="lumen-rates-chart">
			<h3 id="lumen-rates-chart" class="mb-2 text-xs font-semibold text-ink-2">{t('chart.title')}</h3>
			{#if activeBuckets.length === 0}
				<p class="text-xs text-ink-2">{t('chart.empty')}</p>
			{:else}
				<BklitChart spec={chart} height={200} label={t('chart.title')} />
				<ul class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">
					{#each outcomes as outcome (outcome.key)}
						<li class="inline-flex items-center gap-1.5">
							<span class="h-2 w-2 rounded-sm" style:background-color={outcome.color} aria-hidden="true"></span>
							{outcome.label} <span class="tabular-nums text-ink-1">{number(totals.get(outcome.key))}</span>
						</li>
					{/each}
				</ul>
				<details class="mt-2 text-sm">
					<summary class="flex min-h-11 cursor-pointer items-center text-ink-1">{t('chart.details')}</summary>
					<div class="max-h-72 overflow-auto">
						<TableShell>
							<table>
								<caption class="sr-only">{t('chart.title')}</caption>
								<thead><tr>
									<th scope="col">{t('chart.time')}</th>
									{#each outcomes as outcome (outcome.key)}<th scope="col" class="text-right">{outcome.label}</th>{/each}
									<th scope="col" class="text-right">{t('metric.input')}</th><th scope="col" class="text-right">{t('metric.cached')}</th><th scope="col" class="text-right">{t('metric.output')}</th>
								</tr></thead>
								<tbody>{#each activeBuckets as row (row.start)}<tr><th scope="row"><time datetime={row.start}>{formatLimitTime(row.start)}</time></th>{@render bucketCounts(row)}</tr>{/each}</tbody>
							</table>
						</TableShell>
					</div>
				</details>
			{/if}
			{#if rates.history_starts_at}<p class="mt-2 text-xs text-ink-2">{t('history', { time: formatLimitTime(rates.history_starts_at) })}</p>{/if}
		</section>

		<section class="border-t border-line pt-4" aria-labelledby="lumen-rates-models">
			<h3 id="lumen-rates-models" class="mb-2 text-xs font-semibold text-ink-2">{t('models.title')}</h3>
			{#if modelView.rows.length === 0}
				<p class="text-xs text-ink-2">{t('chart.empty')}</p>
			{:else}
				<ResponsiveTable embedded>
					{#snippet cards()}
						{#each modelView.rows as row (row.model)}
							<CompactResourceCard>
								<strong class="break-words text-sm font-medium">{row.model || settingsT('usage.modelFallback')}</strong>
								<dl>{#each countColumns as column (column.key)}<div><dt>{column.label}</dt><dd class="tabular-nums">{number(row[column.key])}</dd></div>{/each}</dl>
							</CompactResourceCard>
						{/each}
					{/snippet}
					{#snippet children()}
						<TableShell>
							<table>
								<caption class="sr-only">{t('models.title')}</caption>
								<thead><tr><TableColumnHeader view={modelView} columnKey="model" />{#each countColumns as column (column.key)}<TableColumnHeader view={modelView} columnKey={column.key} class="text-right" />{/each}</tr></thead>
								<tbody>
									{#each modelView.rows as row (row.model)}
										<tr><th scope="row" class="break-words">{row.model || settingsT('usage.modelFallback')}</th>{#each countColumns as column (column.key)}<td class="text-right tabular-nums">{number(row[column.key])}</td>{/each}</tr>
									{/each}
								</tbody>
							</table>
						</TableShell>
					{/snippet}
				</ResponsiveTable>
			{/if}
		</section>

		<section class="border-t border-line pt-4" aria-labelledby="lumen-rates-limits">
			<h3 id="lumen-rates-limits" class="text-xs font-semibold text-ink-2">{t('limits.title')}</h3>
			<p class="mb-3 mt-1 text-xs text-ink-2">
				{rates.request_limits?.enforced
					? t('limits.minuteLimit', { rpm: number(rates.request_limits.rpm), tpm: number(rates.request_limits.tpm) })
					: t('limits.noMinuteLimit')}
				{t('limits.hold')}
			</p>
			{#if limits.length === 0}
				<p class="text-xs text-ink-2">{t('limits.empty')}</p>
			{:else}
				<ul class="space-y-4">
					{#each limits as entry (`${entry.kind}:${entry.api_key_id}`)}
						{@const percent = limitPercent(entry)}
						{@const remaining = limitRemaining(entry)}
						<li>
							<div class="mb-1 flex flex-wrap items-center gap-2">
								<h4 class="break-words text-sm font-medium text-ink-1">{limitName(entry)}</h4>
								{#if entry.blocked}<Pill tone="danger" size="xs">{t('limits.blocked')}</Pill>{/if}
							</div>
							{#if percent !== null}<UsageBar {percent} tone={entry.blocked ? 'danger' : undefined} label={t('limits.used')} />{/if}
							<dl class="mt-1 grid grid-cols-2 gap-x-4 gap-y-1 text-xs tabular-nums text-ink-1 sm:grid-cols-5">
								<div><dt class="text-ink-2">{t('limits.used')}</dt><dd>{credits(entry.used)}</dd></div>
								<div><dt class="text-ink-2">{t('limits.reserved')}</dt><dd>{credits(entry.reserved)}</dd></div>
								<div><dt class="text-ink-2">{t('limits.remaining')}</dt><dd>{remaining === null ? t('limits.none') : credits(remaining)}</dd></div>
								<div><dt class="text-ink-2">{t('limits.limit')}</dt><dd>{entry.limit === null ? t('limits.none') : credits(entry.limit)}</dd></div>
								<div><dt class="text-ink-2">{t('limits.resets')}</dt><dd>{entry.resets_at ? formatLimitTime(entry.resets_at) : '—'}</dd></div>
							</dl>
						</li>
					{/each}
				</ul>
			{/if}
		</section>

		<section class="border-t border-line pt-4" aria-labelledby="lumen-rates-provider">
			<h3 id="lumen-rates-provider" class="text-xs font-semibold text-ink-2">{t('provider.title')}</h3>
			<p class="mb-3 mt-1 text-xs text-ink-2">{t('provider.shared')}</p>
			{#if rates.provider_limits.length === 0}
				<p class="text-xs text-ink-2">{t('provider.empty')}</p>
			{:else}
				<ul class="space-y-4">
					<!-- Several accounts of one provider may report the same model. -->
					{#each rates.provider_limits as entry, index (index)}
						<li>
							<div class="flex flex-wrap items-center gap-2">
								<h4 class="break-words text-sm font-medium text-ink-1">{entry.provider} · {entry.model}</h4>
								{#if providerObservationStale(entry.observed_at, clock)}<Pill tone="warning" size="xs">{t('provider.stale')}</Pill>{/if}
							</div>
							<p class="text-xs text-ink-2">{t('provider.observed', { time: formatLimitTime(entry.observed_at) })}</p>
							<dl class="mt-1 grid gap-x-4 gap-y-1 text-xs tabular-nums text-ink-1 sm:grid-cols-2 lg:grid-cols-4">
								{#each quotaColumns as column (column.key)}
									{@const quota = entry[column.key]}
									{#if quota}
										<div>
											<dt class="text-ink-2">{column.label}</dt>
											<dd>{t('provider.remaining', { remaining: number(quota.remaining), limit: number(quota.limit) })}</dd>
											{#if quota.resets_at}<dd class="text-ink-2">{quotaReset(quota)}</dd>{/if}
										</div>
									{/if}
								{/each}
							</dl>
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	{/if}
</div>
