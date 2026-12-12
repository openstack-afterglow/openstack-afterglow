<script lang="ts">
	import { untrack } from 'svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import type { ChartDatum, ChartSpec } from '$lib/components/charts/types';
	import {
		domainViewDenied,
		sourceRow,
		usagePath,
		type BillingScope,
		type TimeseriesRow,
		type KeyUsage,
		type ModelUsage,
		type UsageBySource,
		type UsageView
	} from '$lib/api/chatUsage';

	interface Props {
		view?: UsageView;
		/** Lumen refused the domain view; the owner falls back to the personal view. */
		ondenied?: () => void;
	}
	let { view = 'self', ondenied }: Props = $props();

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	// Cumulative access-path totals; selected range drives grouped trend and tables.
	let bySource = $state<UsageBySource[]>([]);
	let bucket = $state<'hour' | 'day' | 'month'>('day');
	let rangeKey = $state<'1d' | '7d' | '30d' | '90d' | '1y'>('30d');
	let groupBy = $state<'model' | 'api_key'>('model');
	let series = $state<TimeseriesRow[]>([]);
	let keys = $state<KeyUsage[]>([]);
	let models = $state<ModelUsage[]>([]);
	let seriesUnavailable = $state(false);
	let keysUnavailable = $state(false);
	let modelsUnavailable = $state(false);
	let loading = $state(true);
	let generation = 0;

	const RANGES: { key: typeof rangeKey; label: string }[] = [
		{ key: '1d', label: '24h' }, { key: '7d', label: '7d' }, { key: '30d', label: '30d' },
		{ key: '90d', label: '90d' }, { key: '1y', label: '1y' }
	];
	const BUCKETS: { key: 'hour' | 'day' | 'month'; label: string }[] = [
		{ key: 'hour', get label() { return t('usage.buckets.hour'); } },
		{ key: 'day', get label() { return t('usage.buckets.day'); } },
		{ key: 'month', get label() { return t('usage.buckets.month'); } }
	];

	const labels = $derived.by(() => [...new Set(series.map((sample) => groupBy === 'model'
		? (sample.model_name || t('usage.modelFallback'))
		: (sample.name || sample.key_prefix || t('usage.keyFallback', { id: sample.api_key_id ?? 0 }))))]);
	const points = $derived.by(() => {
		const buckets = new Map<string, ChartDatum>();
		for (const sample of series) {
			const point = buckets.get(sample.bucket) ?? { bucket: sample.bucket, total: 0 };
			const key = groupBy === 'model'
				? (sample.model_name || t('usage.modelFallback'))
				: (sample.name || sample.key_prefix || t('usage.keyFallback', { id: sample.api_key_id ?? 0 }));
			const value = sample.total_tokens;
			const measured = typeof value === 'number' && Number.isFinite(value);
			point[key] = !measured || point[key] === null ? null : (typeof point[key] === 'number' ? point[key] : 0) + value;
			point.total = !measured || point.total === null ? null : Number(point.total) + value;
			buckets.set(sample.bucket, point);
		}
		return [...buckets.values()].sort((a, b) => String(a.bucket).localeCompare(String(b.bucket)));
	});
	const maxTotal = $derived(Math.max(1, ...points.map((point) => typeof point.total === 'number' && Number.isFinite(point.total) ? point.total : 0)));
	const sortedModels = $derived([...models].sort((a, b) => b.total_tokens - a.total_tokens));
	const web = $derived(sourceRow(bySource, 'web'));
	const apiUse = $derived(sourceRow(bySource, 'api'));
	const payerTotal = $derived.by(() => {
		const total = { user: 0, domain: 0 };
		let found = false;
		for (const sample of series) {
			if (!sample.credited_cost_by_payer) continue;
			found = true;
			total.user += sample.credited_cost_by_payer.user ?? 0;
			total.domain += sample.credited_cost_by_payer.domain ?? 0;
		}
		return found ? total : null;
	});

	function payerSplit(split: Record<BillingScope, number>): string {
		return (['user', 'domain'] as const)
			.filter((scope) => split[scope] > 0)
			.map((scope) => t('usage.payerCredits', { payer: payerLabel(scope), credits: fmtCredit(split[scope]) }))
			.join(' · ');
	}

	function fmt(n: number): string {
		return new Intl.NumberFormat(intlLocale()).format(Math.round(n));
	}
	function fmtCredit(n: number): string {
		return new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 2 }).format(n);
	}
	function payerLabel(scope: BillingScope): string {
		return scope === 'domain' ? t('usage.payer.domain') : t('usage.payer.user');
	}
	function bucketLabel(b: string): string {
		return bucket === 'month' ? b : bucket === 'hour' ? b.slice(5, 16) : b.slice(5);
	}

	const usageChart: ChartSpec = $derived({
		kind: 'bar',
		data: points.map((point) => ({ ...point, bucket: bucketLabel(String(point.bucket)) })),
		xKey: 'bucket',
		series: labels.slice(0, 8).map((label, index) => ({
			key: label, label,
			color: ['var(--color-accent)', 'var(--color-state-success)', 'var(--color-state-warning)', 'var(--color-state-info)'][index % 4]
		})),
		stacked: true,
		orientation: 'horizontal',
		domain: [0, maxTotal],
		formatValue: fmt,
	});

	// One load generation: the view, session and project it was issued for.
	interface UsageRequest { view: UsageView; token: string; projectId: string | undefined; generation: number }

	/** `undefined` when superseded; `null` when the read failed. */
	async function read<T>(path: string, request: UsageRequest): Promise<T | null | undefined> {
		try {
			const result = await api.get<T>(usagePath(path, request.view), request.token, request.projectId);
			return request.generation === generation ? result : undefined;
		} catch (cause) {
			if (request.generation !== generation) return undefined;
			if (request.view === 'domain' && domainViewDenied(cause)) ondenied?.();
			return null;
		}
	}
	async function loadSummary(request: UsageRequest) {
		const s = await read<{ by_source: UsageBySource[] }>('/api/v1/chat/usage', request);
		if (s !== undefined) bySource = s?.by_source ?? [];
	}
	async function loadKeys(request: UsageRequest) {
		const r = await read<{ keys: KeyUsage[] }>(`/api/v1/chat/usage/keys?range=${rangeKey}`, request);
		if (r !== undefined) {
			keysUnavailable = r === null;
			keys = r?.keys ?? [];
		}
	}
	async function loadModels(request: UsageRequest) {
		const r = await read<{ models: ModelUsage[] }>(`/api/v1/chat/usage/models?range=${rangeKey}`, request);
		if (r !== undefined) {
			modelsUnavailable = r === null;
			models = r?.models ?? [];
		}
	}
	async function loadSeries(request: UsageRequest) {
		const r = await read<{ group_by?: string; series: TimeseriesRow[] }>(
			`/api/v1/chat/usage/timeseries?bucket=${bucket}&range=${rangeKey}&group_by=${groupBy}`,
			request
		);
		if (r === undefined) return;
		const rows = r?.series ?? [];
		seriesUnavailable = r === null
			|| (r.group_by !== undefined && r.group_by !== groupBy)
			|| rows.some((row) => groupBy === 'model' ? row.model_name === undefined : row.api_key_id === undefined);
		series = seriesUnavailable ? [] : rows;
	}
	function refreshRange() {
		if (!token) return;
		const request: UsageRequest = { view, token, projectId, generation: ++generation };
		loading = true;
		void Promise.all([loadKeys(request), loadModels(request), loadSeries(request)])
			.finally(() => { if (request.generation === generation) loading = false; });
	}
	function setBucket(next: 'hour' | 'day' | 'month') {
		bucket = next;
		if (next === 'hour' && rangeKey !== '1d' && rangeKey !== '7d') rangeKey = '7d';
		refreshRange();
	}
	function setRange(next: typeof rangeKey) {
		rangeKey = next;
		if (bucket === 'hour' && next !== '1d' && next !== '7d') bucket = 'day';
		refreshRange();
	}
	function setGroup(next: typeof groupBy) {
		groupBy = next;
		refreshRange();
	}
	$effect(() => {
		const requestToken = token;
		if (!requestToken) return;
		const current: UsageRequest = { view, token: requestToken, projectId, generation: ++generation };
		untrack(() => {
			loading = true;
			void Promise.all([loadSummary(current), loadSeries(current), loadKeys(current), loadModels(current)])
				.finally(() => { if (current.generation === generation) loading = false; });
		});
	});

</script>

<div class="space-y-4">
	<!-- 접근경로 분해 -->
	<div>
		<h3 class="mb-2 text-xs font-semibold text-[var(--color-ink-2)]">{t('usage.sourcesTitle')}</h3>
		<div class="grid grid-cols-2 gap-4 divide-x divide-[var(--color-line)]">
			<div class="py-2">
				<div class="text-xs text-[var(--color-ink-2)]">{t('usage.web')}</div>
				<div class="text-sm font-semibold text-[var(--color-ink-1)]">{t('usage.tokens', { count: Math.round(web.tokens) })}</div>
				<div class="text-xs text-[var(--color-ink-2)]">{t('usage.requests', { count: Math.round(web.request_count) })}</div>
			</div>
			<div class="py-2 pl-4">
				<div class="text-xs text-[var(--color-ink-2)]">API</div>
				<div class="text-sm font-semibold text-[var(--color-ink-1)]">{t('usage.tokens', { count: Math.round(apiUse.tokens) })}</div>
				<div class="text-xs text-[var(--color-ink-2)]">{t('usage.requests', { count: Math.round(apiUse.request_count) })}</div>
			</div>
		</div>
	</div>

	<!-- 시계열 (web/api 스택) -->
	<div class="border-t border-[var(--color-line)] pt-4">
		<div class="mb-3 flex flex-wrap items-center justify-between gap-3">
			<h3 class="text-xs font-semibold text-[var(--color-ink-2)]">{t('usage.trendTitle')}</h3>
			<div class="flex flex-wrap gap-1" role="group" aria-label={t('usage.trendTitle')}>
				{#each RANGES as r (r.key)}
					<button type="button" aria-pressed={rangeKey === r.key} class="min-h-11 rounded px-2 py-1 text-xs md:min-h-9 {rangeKey === r.key ? 'bg-[var(--color-surface-selected)] text-ink-0' : 'text-[var(--color-ink-2)]'}" onclick={() => setRange(r.key)}>{r.label}</button>
				{/each}
				{#each BUCKETS as b (b.key)}
					<button type="button" aria-pressed={bucket === b.key} class="min-h-11 rounded px-2 py-1 text-xs md:min-h-9 {bucket === b.key ? 'bg-[var(--color-surface-selected)] text-ink-0' : 'text-[var(--color-ink-2)]'}" onclick={() => setBucket(b.key)}>{b.label}</button>
				{/each}
				<button type="button" aria-pressed={groupBy === 'model'} class="min-h-11 rounded px-2 py-1 text-xs md:min-h-9 {groupBy === 'model' ? 'bg-[var(--color-surface-selected)] text-ink-0' : 'text-[var(--color-ink-2)]'}" onclick={() => setGroup('model')}>{t('usage.modelsTitle')}</button>
				<button type="button" aria-pressed={groupBy === 'api_key'} class="min-h-11 rounded px-2 py-1 text-xs md:min-h-9 {groupBy === 'api_key' ? 'bg-[var(--color-surface-selected)] text-ink-0' : 'text-[var(--color-ink-2)]'}" onclick={() => setGroup('api_key')}>{t('usage.keysTitle')}</button>
			</div>
		</div>
		{#if loading}
			<LoadingState label={t('usage.trendLoading')} />
		{:else if seriesUnavailable}
			<p class="px-1 text-xs text-[var(--color-ink-2)]">{t('usage.unavailable')}</p>
		{:else if points.length === 0}
			<p class="px-1 text-xs text-[var(--color-ink-2)]">{t('usage.empty')}</p>
		{:else}
			<div class="space-y-1">
				<BklitChart spec={usageChart} height={Math.max(144, points.length * 24 + 48)} label={t('usage.trendTitle')} />
				{#if payerTotal}<p class="text-xs text-[var(--color-ink-2)]">{payerSplit(payerTotal)}</p>{/if}
				<div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--color-ink-2)]">
					{#each labels.slice(0, 8) as label, index (label)}
						<span class="inline-flex items-center gap-1.5">
							<span class="h-2 w-2 rounded-sm" style:background-color={['var(--color-accent)', 'var(--color-state-success)', 'var(--color-state-warning)', 'var(--color-state-info)'][index % 4]}></span>
							{label}
						</span>
					{/each}
				</div>
			</div>
		{/if}
	</div>

	<div class="border-t border-[var(--color-line)] pt-4">
		<h3 class="mb-2 text-xs font-semibold text-[var(--color-ink-2)]">{t('usage.modelsTitle')}</h3>
		<ResponsiveTable embedded>
			{#snippet cards()}
				{#if modelsUnavailable}
					<p class="py-2 text-xs text-[var(--color-ink-2)]">{t('usage.unavailable')}</p>
				{:else}
					{#each sortedModels as model (model.model_name)}
						<CompactResourceCard>
							<strong class="break-words text-sm font-medium">{model.model_name || t('usage.modelFallback')}</strong>
							<dl>
								<div><dt>{t('usage.tokensLabel')}</dt><dd>{fmt(model.total_tokens)}</dd></div>
								<div><dt>{t('usage.requestsLabel')}</dt><dd>{fmt(model.request_count)}</dd></div>
								<div><dt>{t('usage.creditsLabel')}</dt><dd>{fmtCredit(model.credited_cost)}</dd></div>
							</dl>
						</CompactResourceCard>
					{:else}
						<p class="py-2 text-xs text-[var(--color-ink-2)]">{t('usage.empty')}</p>
					{/each}
				{/if}
			{/snippet}
			{#snippet children()}
				<TableShell>
					<table>
						<caption class="sr-only">{t('usage.modelsTitle')}</caption>
						<thead><tr><th scope="col">{t('usage.modelsTitle')}</th><th scope="col" class="text-right">{t('usage.tokensLabel')}</th><th scope="col" class="text-right">{t('usage.requestsLabel')}</th><th scope="col" class="text-right">{t('usage.creditsLabel')}</th></tr></thead>
						<tbody>
							{#if modelsUnavailable}
								<tr><td colspan="4">{t('usage.unavailable')}</td></tr>
							{:else}
								{#each sortedModels as model (model.model_name)}
									<tr><th scope="row" class="break-words">{model.model_name || t('usage.modelFallback')}</th><td class="text-right tabular-nums">{fmt(model.total_tokens)}</td><td class="text-right tabular-nums">{fmt(model.request_count)}</td><td class="text-right tabular-nums">{fmtCredit(model.credited_cost)}</td></tr>
								{:else}
									<tr><td colspan="4">{t('usage.empty')}</td></tr>
								{/each}
							{/if}
						</tbody>
					</table>
				</TableShell>
			{/snippet}
		</ResponsiveTable>
	</div>
	<div class="border-t border-[var(--color-line)] pt-4">
		<h3 class="mb-2 text-xs font-semibold text-[var(--color-ink-2)]">{t('usage.keysTitle')}</h3>
		<ResponsiveTable embedded>
			{#snippet cards()}
				{#if keysUnavailable}
					<p class="py-2 text-xs text-[var(--color-ink-2)]">{t('usage.unavailable')}</p>
				{:else}
					{#each keys as k (`${k.api_key_id}:${k.billing_scope ?? ''}`)}
						<CompactResourceCard>
							<div class="flex flex-wrap items-start justify-between gap-2">
								<strong class="break-words text-sm font-medium">{k.name || k.key_prefix || t('usage.keyFallback', { id: k.api_key_id })}</strong>
								{#if k.billing_scope}<Pill size="xs">{payerLabel(k.billing_scope)}</Pill>{/if}
							</div>
							<dl>
								<div><dt>{t('usage.tokensLabel')}</dt><dd>{fmt(k.total_tokens)}</dd></div>
								<div><dt>{t('usage.requestsLabel')}</dt><dd>{fmt(k.request_count)}</dd></div>
								<div><dt>{t('usage.creditsLabel')}</dt><dd>{fmtCredit(k.credited_cost)}</dd></div>
							</dl>
						</CompactResourceCard>
					{:else}
						<p class="py-2 text-xs text-[var(--color-ink-2)]">{t('usage.empty')}</p>
					{/each}
				{/if}
			{/snippet}
			{#snippet children()}
				<TableShell>
					<table>
						<caption class="sr-only">{t('usage.keysTitle')}</caption>
						<thead><tr><th scope="col">{t('usage.keysTitle')}</th><th scope="col" class="text-right">{t('usage.tokensLabel')}</th><th scope="col" class="text-right">{t('usage.requestsLabel')}</th><th scope="col" class="text-right">{t('usage.creditsLabel')}</th><th scope="col">{t('usage.viewLabel')}</th></tr></thead>
						<tbody>
							{#if keysUnavailable}
								<tr><td colspan="5">{t('usage.unavailable')}</td></tr>
							{:else}
								{#each keys as k (`${k.api_key_id}:${k.billing_scope ?? ''}`)}
									<tr><th scope="row" class="break-words">{k.name || k.key_prefix || t('usage.keyFallback', { id: k.api_key_id })}</th><td class="text-right tabular-nums">{fmt(k.total_tokens)}</td><td class="text-right tabular-nums">{fmt(k.request_count)}</td><td class="text-right tabular-nums">{fmtCredit(k.credited_cost)}</td><td>{#if k.billing_scope}<Pill size="xs">{payerLabel(k.billing_scope)}</Pill>{:else}—{/if}</td></tr>
								{:else}
									<tr><td colspan="5">{t('usage.empty')}</td></tr>
								{/each}
							{/if}
						</tbody>
					</table>
				</TableShell>
			{/snippet}
		</ResponsiveTable>
	</div>
</div>
