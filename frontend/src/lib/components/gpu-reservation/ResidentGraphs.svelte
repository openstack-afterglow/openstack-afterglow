<script lang="ts">
	import { api } from '$lib/api/client';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import { TIME_CHART_INSETS, type ChartSeries, type ChartSpec } from '$lib/components/charts/types';
	import { Alert, Card, SelectInput, ToggleGroup } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/gpu-metrics';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { HistoryLane, HistoryResponse, HistoryStatus, ResidentInstance } from '$lib/types/gpuReservation';
	import { gpuModelAt } from '$lib/utils/residentGpu';
	import { HISTORY_TILES, RESIDENT_GRAPHS, SHARED_PARTS, formatMeasure, withSharedMemory, graphMax, laneSeries, type ResidentGraph } from '$lib/utils/residentMetrics';

	/** Every measurement of one instance, large. It reads one period at a time and only for this instance. */
	let { resident, token, projectId }: { resident: ResidentInstance; token: string; projectId: string } = $props();

	const REFRESH_MS = 60_000;
	const PERIODS = { '6h': 0.25, '1d': 1, '3d': 3, '1w': 7, '2w': 14 } as const;
	type Period = keyof typeof PERIODS;
	const id = $props.id();
	let period = $state<Period>('1d');
	let device = $state('all');
	let answer = $state.raw<HistoryResponse | null>(null);
	let failed = $state(false);
	let point = $state<number | null>(null);

	$effect(() => {
		const days = PERIODS[period];
		const step = period === '6h' ? 60 : HISTORY_TILES[period].step;
		const path = resident.resident_id;
		const request = new AbortController();
		answer = null;
		failed = false;
		point = null;
		const read = async (): Promise<void> => {
			const now = Date.now();
			const params = new URLSearchParams({
				from: new Date(now - days * 86_400_000).toISOString(), to: new Date(now).toISOString(), step: String(step), resident_id: path,
				metrics: RESIDENT_GRAPHS.filter((graph) => graph.scope === 'machine' || resident.gpu_count > 0).flatMap((graph) => graph.metrics).join(','),
			});
			try {
				const next = await api.get<HistoryResponse>(`/api/v1/gpu-reservations/resident-metrics/history?${params}`, token, projectId, { signal: request.signal, refresh: true });
				if (request.signal.aborted) return;
				answer = next;
				failed = false;
			} catch {
				if (!request.signal.aborted) failed = true;
			}
		};
		void read();
		const timer = setInterval(() => { if (document.visibilityState === 'visible') void read(); }, REFRESH_MS);
		return () => { request.abort(); clearInterval(timer); };
	});

	const lane = $derived<HistoryLane | undefined>(answer?.lanes[0] && withSharedMemory(answer.lanes[0]));
	const gpu = $derived(device === 'all' ? undefined : Number(device));
	const last = $derived(Math.max(0, (answer?.count ?? 1) - 1));
	const index = $derived(Math.min(point ?? last, last));
	const at = $derived(answer ? (answer.start + index * answer.step_s) * 1000 : 0);
	const timeFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
	const axisFormat = $derived(new Intl.DateTimeFormat(intlLocale(), period === '1d'
		? { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } : { month: 'numeric', day: 'numeric' }));
	const graphs = $derived(RESIDENT_GRAPHS.filter((graph) => (graph.scope === 'gpu' ? resident.gpu_count > 0 : gpu === undefined)));
	const scopeOf = (graph: ResidentGraph): number | undefined => (graph.scope === 'gpu' ? gpu : undefined);
	const drawn = $derived(graphs.filter((graph) => graph.metrics.some((metric) => laneSeries(lane, metric, scopeOf(graph))?.status === 'available')));

	function absent(status: HistoryStatus): string {
		return graphs.flatMap((graph) => graph.metrics.filter((metric) => (laneSeries(lane, metric, scopeOf(graph))?.status ?? 'not_collected') === status))
			.map((metric) => t(`metric.${metric}`)).join(', ');
	}

	function chart(graph: ResidentGraph): ChartSpec {
		const start = answer!.start;
		const step = answer!.step_s;
		const found = graph.metrics.map((metric) => laneSeries(lane, metric, scopeOf(graph)));
		const unit = found.find((series) => series)?.unit ?? '';
		const largest = Math.max(0, ...found.flatMap((series) => series?.values.filter((value) => value !== null) ?? []));
		const series: ChartSeries[] = graph.metrics.flatMap((metric, position) => found[position]?.status === 'available' ? [{
			key: metric, label: t(`metric.${metric}`), color: position ? 'var(--color-warm)' : 'var(--color-chart-1)', area: position === 0, dashed: position === 1,
		}] : []);
		return {
			kind: 'time-series', xKey: 'at', series, domain: [0, graph.max ?? graphMax(largest, graph, unit)], tooltips: false, timeTickCount: 3,
			data: Array.from({ length: answer!.count }, (_, slot) => ({
				at: (start + slot * step) * 1000, ...Object.fromEntries(graph.metrics.map((metric, position) => [metric, found[position]?.values[slot] ?? null])),
			})),
			formatValue: (value) => formatMeasure(value, unit, intlLocale()),
			formatTime: (time) => timeFormat.format(time),
			formatAxisTime: (time) => axisFormat.format(time),
		};
	}

	/** The shared pool: the whole use drawn in the GPU colour, and the system's part over it, up to the size of the pool. */
	const poolSize = $derived(Math.max(0, ...(lane?.memory_split?.total.values.filter((value) => value !== null) ?? [])));

	function sharedChart(): ChartSpec {
		const { gpu: held, system } = lane!.memory_split!;
		return {
			kind: 'time-series', xKey: 'at', domain: [0, poolSize || 1], tooltips: false, timeTickCount: 3,
			series: [
				{ key: 'used', label: t('shared.shared_gpu'), color: 'var(--color-chart-2)', area: true },
				{ key: 'system', label: t('shared.shared_system'), color: 'var(--color-chart-3)', area: true },
			],
			data: Array.from({ length: answer!.count }, (_, slot) => {
				const rest = system.values[slot] ?? null;
				const gpuPart = held.values[slot] ?? null;
				return { at: (answer!.start + slot * answer!.step_s) * 1000, system: rest, used: rest === null || gpuPart === null ? null : rest + gpuPart };
			}),
			formatValue: (value) => formatMeasure(value, 'B', intlLocale()),
			formatTime: (time) => timeFormat.format(time),
			formatAxisTime: (time) => axisFormat.format(time),
		};
	}

	function pointAt(event: PointerEvent & { currentTarget: HTMLDivElement }): void {
		const { left, width } = event.currentTarget.getBoundingClientRect();
		if (!width) return;
		point = Math.max(0, Math.min(last, Math.round((event.clientX - left) / width * last)));
	}

	function pointKey(event: KeyboardEvent): void {
		if (event.key === 'Escape') point = null;
		else if (event.key === 'Home') point = 0;
		else if (event.key === 'End') point = last;
		else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
			point = Math.max(0, Math.min(last, index + (event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 12 : 1)));
		} else return;
		event.preventDefault();
	}

	function value(graph: ResidentGraph, position: number): string {
		const series = laneSeries(lane, graph.metrics[position]!, scopeOf(graph));
		return formatMeasure(series?.values[index], series?.unit ?? '', intlLocale());
	}
</script>

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('detail.title')}</h2>
		<p class="mt-1 text-sm text-ink-2">{t('detail.description')}</p>
		<div class="my-3 flex flex-wrap items-center gap-3">
			<ToggleGroup value={period} ariaLabel={t('detail.range')} onchange={(next) => (period = next as Period)} options={[
				{ value: '6h', label: tr('timeline.rangeSixHours') }, { value: '1d', label: tr('timeline.rangeDay') }, { value: '3d', label: tr('timeline.rangeThreeDays') },
				{ value: '1w', label: tr('timeline.rangeWeek') }, { value: '2w', label: tr('timeline.rangeTwoWeeks') },
			]} />
			{#if resident.gpu_count > 1}
				<div class="w-full sm:w-72">
					<SelectInput id={`${id}-gpu`} ariaLabel={t('detail.device')} value={device} onchange={(event) => (device = (event.currentTarget as HTMLSelectElement).value)}>
						<option value="all">{t('detail.whole')}</option>
						{#each { length: resident.gpu_count } as _, number (number)}
							{@const model = gpuModelAt(resident, number, lane?.gpu_models)}
							<option value={String(number)}>GPU {number}{model ? ` · ${model}` : ''}</option>
						{/each}
					</SelectInput>
				</div>
			{/if}
		</div>
		{#if failed}<Alert tone="warning">{t('detail.loadError')}</Alert>{/if}
		{#if !answer && !failed}<LoadingState variant="section" />
		{:else if answer && lane}
			{#if drawn.length}
				<p class="text-sm tabular-nums text-ink-2" id={`${id}-readout`} aria-live={point === null ? 'off' : 'polite'}>{timeFormat.format(at)}</p>
				<div class="mt-2 grid min-w-0 gap-6 lg:grid-cols-2">
					{#if lane.memory_split}
						<div class="min-w-0" data-graph="shared">
							<h3 class="text-sm font-semibold text-ink-0">{t('shared.title')}{poolSize ? ` · ${formatMeasure(poolSize, 'B', intlLocale())}` : ''}</h3>
							<ul class="mb-1 flex flex-wrap gap-x-4 text-xs text-ink-1">
								{#each SHARED_PARTS as part (part)}
									{@const amount = lane.metrics[part]?.values[index]}
									<li class="flex items-center gap-1.5"><span class="swatch swatch-{part}" aria-hidden="true"></span>{t(`shared.${part}`)} <strong class="tabular-nums">{amount == null ? t('shared.unknown') : formatMeasure(amount, 'B', intlLocale())}</strong></li>
								{/each}
							</ul>
							{#if lane.memory_split.gpu.status === 'available'}<BklitChart spec={sharedChart()} height={200} label={t('shared.title')} />{/if}
						</div>
					{/if}
					{#each drawn as graph (graph.key)}
						<div class="min-w-0" data-graph={graph.key}>
							<h3 class="text-sm font-semibold text-ink-0">{t(`graph.${graph.key}`)}</h3>
							<ul class="mb-1 flex flex-wrap gap-x-4 text-xs text-ink-1">
								{#each graph.metrics as metric, position (metric)}
									<li class="flex items-center gap-1.5"><span class="mark" class:mark-second={position === 1} aria-hidden="true"></span>{t(`metric.${metric}`)} <strong class="tabular-nums">{value(graph, position)}</strong></li>
								{/each}
							</ul>
							<div class="relative">
								<BklitChart spec={chart(graph)} height={200} label={t(`graph.${graph.key}`)} />
								<div class="graph-pointer" role="group" tabindex="0" aria-label={t(`graph.${graph.key}`)} aria-describedby={`${id}-readout`}
									style:inset={`${TIME_CHART_INSETS.top}px ${TIME_CHART_INSETS.right}px ${TIME_CHART_INSETS.bottom}px ${TIME_CHART_INSETS.left}px`}
									onpointerdown={pointAt} onpointermove={(event) => { if (event.pointerType !== 'touch') pointAt(event); }}
									onpointerleave={(event) => { if (event.pointerType !== 'touch') point = null; }} onkeydown={pointKey} onblur={() => (point = null)}>
									{#if point !== null}<span class="graph-cursor" style:left={`${last ? index / last * 100 : 0}%`} aria-hidden="true"></span>{/if}
								</div>
							</div>
						</div>
					{/each}
				</div>
			{/if}
			{@const never = absent('not_provided')}
			{@const nothing = [absent('not_collected'), absent('unavailable')].filter(Boolean).join(', ')}
			{#if never}<p class="mt-4 text-sm text-ink-2">{t('detail.noProvided', { items: never })}</p>{/if}
			{#if nothing}<p class="mt-2 text-sm text-ink-2">{t('detail.noCollected', { items: nothing })}</p>{/if}
		{/if}
	</Card>
</section>

<style>
	.graph-pointer { position: absolute; touch-action: pan-y; }
	.graph-pointer:focus-visible { outline: 2px solid var(--color-accent); }
	.graph-cursor { position: absolute; inset-block: 0; border-inline-start: 1px solid var(--color-accent); pointer-events: none; }
	.mark { flex: none; width: 1rem; border-top: 0.1875rem solid var(--color-chart-1); }
	.swatch { flex: none; width: 1rem; height: 0.625rem; border: 1px solid var(--color-line-2); }
	.swatch-shared_gpu { background: var(--color-chart-2); }
	.swatch-shared_system { background: var(--color-chart-3); }
	.mark-second { border-top: 0.1875rem dashed var(--color-warm); }
</style>
