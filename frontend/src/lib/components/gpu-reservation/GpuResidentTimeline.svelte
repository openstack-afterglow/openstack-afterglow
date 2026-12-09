<script lang="ts">
	import { tick, untrack } from 'svelte';
	import { Alert, Button, Pill, TextInput, ToggleGroup } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { residentStatusLabel } from '$lib/utils/residentStatus';
	import type { GpuReservation, ResidentInstance, ResidentLaneMetrics } from '$lib/types/gpuReservation';
	import {
		HOUR_MS, MAX_HORIZON_MS, residentWindowTaken, selectResidentWindow,
		statusHoldsResidentWindow, type ReservationSelection,
	} from '$lib/utils/gpuReservationWindow';
	import {
		TIMELINE_RANGES,
		clipBlock,
		formatPercent,
		latestValue,
		percentAt,
		sparkline,
		timelineTicks,
		timelineWindow,
		type TimelineRange,
	} from '$lib/utils/gpuTimeline';

	interface Props {
		lanes: ResidentInstance[];
		metrics: ResidentLaneMetrics[];
		metricsError?: boolean;
		stepSeconds?: number;
		reservations: GpuReservation[];
		range: TimelineRange;
		now: number;
		offset: number;
		historyMs: number;
		canRegister: boolean;
		selectedId: string | null;
		statusLabel: (status: string) => string;
		onrange: (range: TimelineRange) => void;
		onnavigate: (offset: number) => void;
		onregister: (residentId?: string, selection?: ReservationSelection) => void;
		onselect: (reservationId: string) => void;
	}

	let {
		lanes,
		metrics,
		metricsError = false,
		stepSeconds = 60,
		reservations,
		range,
		now,
		offset,
		historyMs,
		canRegister,
		selectedId,
		statusLabel,
		onrange,
		onnavigate,
		onregister,
		onselect,
	}: Props = $props();

	let scroller = $state<HTMLDivElement>();
	let search = $state('');
	let selectionError = $state('');
	let drag = $state<{ id: number; residentId: string; anchorX: number; anchor: number; selection: ReservationSelection | null } | null>(null);
	let suppressClick = false;

	// Start with "now" in view; a phone shows only a slice of the axis. Later refreshes never move the scroll.
	$effect(() => {
		range;
		offset;
		lanes.length;
		const element = scroller;
		if (!element) return;
		void tick().then(() => {
			const label = element.querySelector<HTMLElement>('.timeline-label')?.offsetWidth ?? 0;
			const track = element.scrollWidth - label;
			const target = label + (track * untrack(() => nowInView ? nowPercent : 15)) / 100 - element.clientWidth * 0.5;
			element.scrollLeft = Math.max(0, target);
		});
	});

	const CHART_WIDTH = 1000;
	const CHART_HEIGHT = 48;
	const view = $derived(timelineWindow(range, now, offset));
	const ticks = $derived(timelineTicks(view));
	const nowPercent = $derived(percentAt(now, view));
	const nowInView = $derived(nowPercent >= 0 && nowPercent <= 100);
	const rangeIndex = $derived(TIMELINE_RANGES.indexOf(range));
	const query = $derived(search.trim().toLocaleLowerCase(intlLocale()));
	const visibleLanes = $derived(query ? lanes.filter((lane) => lane.name.toLocaleLowerCase(intlLocale()).includes(query)) : lanes);
	const firstBookableLane = $derived(visibleLanes.find((lane) => lane.status !== 'removing'));
	const metricsById = $derived(new Map(metrics.map((lane) => [lane.resident_id, lane])));
	const rangeOptions = $derived([
		{ value: '6h', label: t('timeline.rangeSixHours') },
		{ value: '1d', label: t('timeline.rangeDay') },
		{ value: '3d', label: t('timeline.rangeThreeDays') },
		{ value: '1w', label: t('timeline.rangeWeek') },
		{ value: '4w', label: t('timeline.rangeFourWeeks') },
	]);

	const dateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', weekday: 'short' }));
	const hourFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { hour: '2-digit', hour12: false }));
	const timeFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }));
	const durationFormat = $derived(new Intl.NumberFormat(intlLocale(), { style: 'unit', unit: 'hour', unitDisplay: 'short', maximumFractionDigits: 2 }));

	function navigate(direction: -1 | 0 | 1): void {
		selectionError = '';
		const home = timelineWindow(range, now);
		const shifted = offset + direction * (view.end - view.start) * 0.8;
		onnavigate(direction === 0 ? 0 : Math.min(now + MAX_HORIZON_MS - home.end, Math.max(now - historyMs - home.start, shifted)));
	}

	function trackTime(target: EventTarget | null, x: number): number {
		const bounds = (target as HTMLButtonElement).getBoundingClientRect();
		const percent = Math.min(1, Math.max(0, (x - bounds.left) / bounds.width));
		return view.start + (view.end - view.start) * percent;
	}

	function startDrag(event: PointerEvent, residentId: string): void {
		suppressClick = false;
		if (event.button !== 0 || event.pointerType === 'touch' || drag) return;
		const target = event.currentTarget as HTMLButtonElement;
		target.setPointerCapture?.(event.pointerId);
		drag = { id: event.pointerId, residentId, anchorX: event.clientX, anchor: trackTime(target, event.clientX), selection: null };
	}

	function moveDrag(event: PointerEvent): void {
		if (!drag || event.pointerId !== drag.id || (!drag.selection && Math.abs(drag.anchorX - event.clientX) <= 4)) return;
		drag.selection = selectResidentWindow(drag.anchor, trackTime(event.currentTarget, event.clientX), Date.now(), true);
	}

	function finishDrag(event: PointerEvent): void {
		if (!drag || event.pointerId !== drag.id) return;
		moveDrag(event);
		const { selection, residentId } = drag;
		drag = null;
		if (!selection) return;
		suppressClick = true;
		registerWindow(residentId, selection);
	}

	function registerWindow(residentId: string, selection: ReservationSelection): void {
		const { start, end } = selection;
		if (start > now + MAX_HORIZON_MS) {
			selectionError = t('error.gpu_reservation_start_too_far');
		} else if (residentWindowTaken(reservations, residentId, start, end)) {
			selectionError = t('error.gpu_resident_window_taken');
		} else {
			selectionError = '';
			onregister(residentId, selection);
		}
	}

	function clickTrack(event: MouseEvent, residentId: string): void {
		if (event.detail === 0) {
			selectionError = '';
			onregister(residentId);
		} else if (!suppressClick) {
			const at = trackTime(event.currentTarget, event.clientX);
			registerWindow(residentId, selectResidentWindow(at, at, Date.now(), false));
		}
		suppressClick = false;
	}

	function laneBlocks(residentId: string) {
		return reservations
			.filter((row) => row.resident_id === residentId && (statusHoldsResidentWindow(row.status) || row.status === 'completed' || row.status === 'closed'))
			.map((row) => ({ row, block: clipBlock(row.starts_at, row.ends_at, view) }))
			.filter((item): item is { row: GpuReservation; block: NonNullable<ReturnType<typeof clipBlock>> } => item.block !== null);
	}

	function reading(lane: ResidentLaneMetrics | undefined, key: 'gpu_util' | 'gpu_mem' | 'cpu' | 'memory'): number | null {
		return latestValue(lane?.metrics[key]?.series);
	}
</script>

<section aria-labelledby="gpu-timeline-title" class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
		<div class="min-w-0">
			<h2 id="gpu-timeline-title" class="text-lg font-semibold text-ink-0">{t('timeline.title')}</h2>
			<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('timeline.description')}</p>
		</div>
		{#if canRegister}
			<Button disabled={!firstBookableLane} onclick={() => { selectionError = ''; onregister(firstBookableLane?.resident_id); }}>{t('reserve.title')}</Button>
		{/if}
	</div>
	<div class="mb-3 flex flex-wrap items-center gap-2">
		<div class="flex flex-wrap items-center gap-2" role="group" aria-label={t('timeline.navigation')}>
			<Button variant="secondary" size="sm" disabled={view.start <= now - historyMs} onclick={() => navigate(-1)}>{t('timeline.previous')}</Button>
			<Button variant="secondary" size="sm" onclick={() => navigate(0)}>{t('timeline.now')}</Button>
			<Button variant="secondary" size="sm" disabled={view.end >= now + MAX_HORIZON_MS} onclick={() => navigate(1)}>{t('timeline.next')}</Button>
		</div>
		<ToggleGroup value={range} options={rangeOptions} onchange={(value) => onrange(value as TimelineRange)} ariaLabel={t('timeline.rangeLabel')} />
		<div class="flex items-center gap-2" role="group" aria-label={t('timeline.zoom')}>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomOut')} disabled={rangeIndex === TIMELINE_RANGES.length - 1} onclick={() => onrange(TIMELINE_RANGES[rangeIndex + 1])}>−</Button>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomIn')} disabled={rangeIndex === 0} onclick={() => onrange(TIMELINE_RANGES[rangeIndex - 1])}>+</Button>
		</div>
	</div>
	<div class="mb-3 flex flex-wrap items-center justify-between gap-2">
		<p class="text-sm tabular-nums text-ink-1" aria-live="polite">{timeFormat.format(view.start)} – {timeFormat.format(view.end)}</p>
		<div class="w-full sm:w-auto"><TextInput type="search" bind:value={search} ariaLabel={t('timeline.search')} placeholder={t('timeline.search')} /></div>
	</div>

	{#if metricsError}<Alert tone="warning" class="mb-3">{t('timeline.metricsError')}</Alert>{/if}
	{#if selectionError}<Alert tone="warning" class="mb-3">{selectionError}</Alert>{/if}

	{#if lanes.length === 0}
		<p class="text-sm text-ink-2">{t('timeline.empty')}</p>
	{:else if visibleLanes.length === 0}
		<p class="text-sm text-ink-2">{t('timeline.noMatches')}</p>
	{:else}
		<ul class="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2" aria-hidden="true">
			<li class="flex items-center gap-1.5"><span class="legend-swatch" style:background="var(--color-chart-1)"></span>{t('timeline.gpuUtil')}</li>
			<li class="flex items-center gap-1.5"><span class="legend-swatch" style:background="var(--color-chart-2)"></span>{t('timeline.gpuMem')}</li>
		</ul>
		<p class="mb-2 text-xs text-ink-3 md:hidden">{t('timeline.scrollHint')}</p>
		<div bind:this={scroller} class="timeline-scroll overflow-x-auto rounded-md border border-line">
			<div class="timeline-grid">
				<div class="timeline-label axis-corner"></div>
				<div class="axis" aria-hidden="true">
					{#each ticks as tick (tick.at)}
						<span class="axis-tick" class:axis-major={tick.major} style:left="{percentAt(tick.at, view)}%">{tick.major ? dateFormat.format(tick.at) : hourFormat.format(tick.at)}</span>
					{/each}
					{#if nowInView}<span class="axis-now" style:left="{nowPercent}%">{t('timeline.now')}</span>{/if}
				</div>

				{#each visibleLanes as lane (lane.resident_id)}
					{@const series = metricsById.get(lane.resident_id)}
					{@const util = sparkline(series?.metrics.gpu_util?.series ?? [], view, CHART_WIDTH, CHART_HEIGHT, { stepSeconds })}
					{@const mem = sparkline(series?.metrics.gpu_mem?.series ?? [], view, CHART_WIDTH, CHART_HEIGHT, { stepSeconds })}
					<div class="timeline-label lane-label">
						<p class="truncate font-medium text-ink-0" title={lane.name}>{lane.name}</p>
						<p class="text-xs text-ink-2">{lane.gpu_profile} ×{lane.gpu_count}</p>
						<div class="mt-1"><Pill size="xs" tone={lane.ready ? 'success' : lane.status === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(lane.status)}</Pill></div>
						<p class="mt-2 text-xs tabular-nums text-ink-2">
							{t('timeline.gpuUtil')} {formatPercent(reading(series, 'gpu_util'))}<br />
							{t('timeline.gpuMem')} {formatPercent(reading(series, 'gpu_mem'))}<br />
							{t('timeline.cpu')} {formatPercent(reading(series, 'cpu'))} · {t('timeline.memory')} {formatPercent(reading(series, 'memory'))}
						</p>
					</div>
					<div class="track" role="group" aria-label={t('timeline.lane', { name: lane.name })}>
						{#each ticks as tick (tick.at)}<span class="track-line" class:track-major={tick.major} style:left="{percentAt(tick.at, view)}%" aria-hidden="true"></span>{/each}
						<span class="track-future" style:left="{Math.min(Math.max(nowPercent, 0), 100)}%" aria-hidden="true"></span>
						<svg class="chart" viewBox="0 0 {CHART_WIDTH} {CHART_HEIGHT}" preserveAspectRatio="none" aria-hidden="true">
							{#each util.area as path}<path d={path} class="area-util" />{/each}
							{#each mem.line as path}<path d={path} class="line-mem" vector-effect="non-scaling-stroke" />{/each}
							{#each util.line as path}<path d={path} class="line-util" vector-effect="non-scaling-stroke" />{/each}
						</svg>
						{#if !series || !series.metrics.gpu_util?.series.length}
							<p class="no-data">{t('timeline.noMetrics')}</p>
						{/if}
						{#if canRegister && lane.status !== 'removing'}
							<button type="button" class="track-create" aria-haspopup="dialog" aria-label={t('timeline.registerLane', { name: lane.name })}
								onpointerdown={(event) => startDrag(event, lane.resident_id)} onpointermove={moveDrag} onpointerup={finishDrag}
								onpointercancel={() => (drag = null)} onlostpointercapture={() => (drag = null)}
								onclick={(event) => clickTrack(event, lane.resident_id)}
							></button>
						{/if}
						{#if drag?.residentId === lane.resident_id && drag.selection}
							{@const left = percentAt(drag.selection.start, view)}
							{@const right = percentAt(drag.selection.end, view)}
							<span class="selection" class:selection-taken={residentWindowTaken(reservations, lane.resident_id, drag.selection.start, drag.selection.end)}
								style:left="{left}%" style:width="{right - left}%" aria-hidden="true"></span>
						{/if}
						{#each laneBlocks(lane.resident_id) as item (item.row.reservation_id)}
							{@const own = item.row.can_manage}
							{@const who = own ? t('timeline.ownReservation') : t('timeline.otherReservation')}
							{@const duration = durationFormat.format((Date.parse(item.row.ends_at) - Date.parse(item.row.starts_at)) / HOUR_MS)}
							{@const description = t('timeline.blockLabel', { status: own ? item.row.access?.user ?? who : who, start: timeFormat.format(Date.parse(item.row.starts_at)), end: timeFormat.format(Date.parse(item.row.ends_at)) })}
							<button
								type="button"
								class="block"
								class:block-own={own}
								class:block-selected={selectedId === item.row.reservation_id}
								class:block-cut-start={item.block.clippedStart}
								class:block-cut-end={item.block.clippedEnd}
								style:left="{item.block.left}%"
								style:width="{item.block.width}%"
								aria-pressed={selectedId === item.row.reservation_id}
								aria-haspopup="dialog"
								aria-label={`${who} · ${description} · ${duration}`}
								title={`${description} · ${duration} · ${statusLabel(item.row.status)}`}
								onclick={() => onselect(item.row.reservation_id)}
							>
								<span class="block-text">{who}</span>
							</button>
						{/each}
						{#if nowInView}<span class="track-now" style:left="{nowPercent}%" aria-hidden="true"></span>{/if}
					</div>
				{/each}
			</div>
		</div>
	{/if}
</section>

<style>
	.timeline-grid {
		display: grid;
		grid-template-columns: 11rem minmax(36rem, 1fr);
		min-width: 47rem;
	}
	@media (max-width: 40rem) {
		.timeline-grid {
			grid-template-columns: 8.25rem minmax(36rem, 1fr);
			min-width: 44rem;
		}
	}
	.timeline-label {
		position: sticky;
		left: 0;
		z-index: 3;
		background: var(--color-surface-base);
		border-right: 1px solid var(--color-line);
		padding: 0.5rem 0.75rem;
		min-width: 0;
	}
	.lane-label {
		border-top: 1px solid var(--color-line);
	}
	.axis-corner {
		padding: 0;
	}
	.axis {
		position: relative;
		height: 2.25rem;
		background: var(--color-surface-sunken);
		border-bottom: 1px solid var(--color-line);
		overflow: hidden;
	}
	.axis-tick {
		position: absolute;
		top: 0.5rem;
		transform: translateX(-50%);
		font-size: var(--type-identifier);
		color: var(--color-ink-3);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.axis-major {
		color: var(--color-ink-0);
		font-weight: 600;
	}
	.axis-now {
		position: absolute;
		bottom: 0;
		transform: translateX(-50%);
		padding: 0 0.375rem;
		border-radius: 0.25rem;
		font-size: var(--type-identifier);
		background: var(--color-state-danger);
		color: var(--color-surface-base);
		white-space: nowrap;
	}
	.track {
		position: relative;
		min-height: 7.75rem;
		border-top: 1px solid var(--color-line);
		overflow: hidden;
	}
	.track-line {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 1px;
		background: color-mix(in oklab, var(--color-line) 70%, transparent);
	}
	.track-major {
		background: var(--color-line-2);
	}
	.track-future {
		position: absolute;
		top: 0;
		bottom: 0;
		right: 0;
		background: color-mix(in oklab, var(--color-surface-sunken) 55%, transparent);
	}
	.track-now {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 2px;
		margin-left: -1px;
		background: var(--color-state-danger);
		pointer-events: none;
		z-index: 2;
	}
	.chart {
		position: absolute;
		left: 0;
		right: 0;
		bottom: 0.25rem;
		width: 100%;
		height: 3.25rem;
	}
	.area-util {
		fill: color-mix(in oklab, var(--color-chart-1) 22%, transparent);
	}
	.line-util,
	.line-mem {
		fill: none;
		stroke-width: 1.5;
		stroke-linejoin: round;
	}
	.line-util {
		stroke: var(--color-chart-1);
	}
	.line-mem {
		stroke: var(--color-chart-2);
	}
	.no-data {
		position: absolute;
		left: 0.5rem;
		bottom: 0.75rem;
		font-size: var(--type-support);
		color: var(--color-ink-3);
	}
	.track-create {
		position: absolute;
		inset: 0;
		cursor: crosshair;
		user-select: none;
	}
	.track-create:focus-visible {
		outline: 2px solid var(--color-accent);
		outline-offset: -2px;
	}
	.selection {
		position: absolute;
		top: 0.5rem;
		height: 2.5rem;
		background: color-mix(in oklab, var(--color-accent) 30%, transparent);
		border: 1px dashed var(--color-accent);
		border-radius: 0.375rem;
		pointer-events: none;
	}
	.selection-taken {
		background: color-mix(in oklab, var(--color-state-danger) 30%, transparent);
		border-color: var(--color-state-danger);
	}
	.legend-swatch {
		display: inline-block;
		width: 0.75rem;
		height: 0.25rem;
		border-radius: 999px;
	}
	.block {
		position: absolute;
		top: 0.5rem;
		height: 2.5rem;
		min-width: 0.5rem;
		padding: 0 0.5rem;
		border: 1px solid var(--color-line-2);
		border-radius: 0.375rem;
		background: color-mix(in oklab, var(--color-surface-selected) 88%, transparent);
		color: var(--color-ink-1);
		font-size: var(--type-support);
		text-align: left;
		overflow: hidden;
		z-index: 1;
		cursor: pointer;
	}
	.block-own {
		background: color-mix(in oklab, var(--color-accent) 24%, var(--color-surface-base));
		border-color: color-mix(in oklab, var(--color-accent) 55%, transparent);
		color: var(--color-ink-0);
		font-weight: 600;
	}
	.block-selected {
		outline: 2px solid var(--color-accent);
		outline-offset: 1px;
	}
	.block:focus-visible {
		outline: 2px solid var(--color-accent);
		outline-offset: 2px;
	}
	.block-cut-start {
		border-top-left-radius: 0;
		border-bottom-left-radius: 0;
	}
	.block-cut-end {
		border-top-right-radius: 0;
		border-bottom-right-radius: 0;
	}
	.block-text {
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		line-height: 2.5rem;
	}
</style>
