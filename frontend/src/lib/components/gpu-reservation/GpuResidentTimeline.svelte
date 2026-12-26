<script lang="ts">
	import { gpuLabel } from '$lib/utils/residentGpu';
	import { interceptResidentDetail, residentDetailHref } from './residentDetailLink';
	import { tick, untrack, type Snippet } from 'svelte';
	import { Alert, Button, Pill, SelectInput, TextInput, ToggleGroup } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { residentStatusLabel } from '$lib/utils/residentStatus';
	import type { GpuReservation, ResidentInstance, ResidentLaneMetrics, TimelineMetrics } from '$lib/types/gpuReservation';
	import type { FlavorOption } from '$lib/types/flavor';
	import {
		HOUR_MS, MAX_HORIZON_MS, QUARTER_HOUR_MS, defaultResidentSelection, residentWindowConflict, residentWindowTaken, selectResidentWindow,
		statusHoldsResidentWindow, type ReservationSelection,
	} from '$lib/utils/gpuReservationWindow';
	import {
		TIMELINE_RANGES,
		clipBlock,
		formatPercent,
		gpuIndexes,
		latestValue,
		percentAt,
		residentIpSuffix,
		sparkline,
		timelineTicks,
		timelineWindow,
		type TimelineRange,
	} from '$lib/utils/gpuTimeline';

	interface Props {
		lanes: ResidentInstance[];
		flavors?: FlavorOption[];
		username?: string | null;
		list?: Snippet;
		refresh?: Snippet;
		onopendetail?: (id: string) => void;
		onopenkeys?: () => void;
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
		flavors = [],
		username = null,
		list,
		refresh,
		onopenkeys,
		onopendetail,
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
	let sort = $state('name');
	let bookedOnly = $state(false);
	let compact = $state(false);
	let viewMode = $state('grid');
	let preview = $state<{ at: number; x: number; y: number } | null>(null);
	let selectionError = $state('');
	let drag = $state<{ id: number; residentId: string; gpuIndex?: number; anchorX: number; anchor: number; selection: ReservationSelection | null } | null>(null);
	let suppressClick = false;

	// A refresh replaces the array; only a changed row count may move the scroll.
	const laneCount = $derived(lanes.length);
	// Start with "now" in view; a phone shows only a slice of the axis. Later refreshes never move the scroll.
	$effect(() => {
		range;
		offset;
		laneCount;
		const element = scroller;
		if (!element) return;
		void tick().then(() => {
			const label = [...element.querySelectorAll<HTMLElement>('.axis-label')].reduce((width, cell) => width + cell.offsetWidth, 0);
			const track = element.scrollWidth - label;
			const target = (track * untrack(() => nowInView ? nowPercent : 5)) / 100 - (element.clientWidth - label) * 0.5;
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
	const flavorById = $derived(new Map(flavors.map((flavor) => [flavor.id, flavor])));
	const query = $derived(search.trim().toLocaleLowerCase(intlLocale()));
	const bookingCounts = $derived.by(() => {
		const counts = new Map<string, number>();
		for (const row of reservations) {
			if (row.resident_id && shownStatus(row.status) && Date.parse(row.starts_at) < view.end && Date.parse(row.ends_at) > view.start) {
				counts.set(row.resident_id, (counts.get(row.resident_id) ?? 0) + 1);
			}
		}
		return counts;
	});
	const visibleLanes = $derived.by(() => {
		const visible = lanes.filter((lane) => {
			if (bookedOnly && !bookingCounts.has(lane.resident_id)) return false;
			if (!query) return true;
			const flavor = flavorById.get(lane.flavor_id ?? '');
			return `${lane.name} ${gpuLabel(lane)} ${lane.floating_ip ?? ''} ${flavor ? `${flavor.vcpus} vCPU ${ramLabel(flavor.ram)}` : ''}`
				.toLocaleLowerCase(intlLocale()).includes(query);
		});
		const collator = new Intl.Collator(intlLocale(), { numeric: true });
		return visible.sort((a, b) => (sort === 'bookings'
			? (bookingCounts.get(b.resident_id) ?? 0) - (bookingCounts.get(a.resident_id) ?? 0)
			: sort === 'gpus' ? b.gpu_count - a.gpu_count : 0) || collator.compare(a.name, b.name));
	});
	const firstBookableLane = $derived(visibleLanes.find((lane) => lane.status !== 'removing') ?? lanes.find((lane) => lane.status !== 'removing'));
	const metricsById = $derived(new Map(metrics.map((lane) => [lane.resident_id, lane])));
	const latestSample = $derived.by(() => {
		let latest: number | undefined;
		for (const lane of metrics) {
			for (const metric of [lane.metrics, ...Object.values(lane.gpu_metrics ?? {})].flatMap(Object.values)) {
				const sample = metric?.series.at(-1);
				if (sample && (latest === undefined || sample.ts > latest)) latest = sample.ts;
			}
		}
		return latest;
	});
	const rangeOptions = $derived([
		...(range === '6h' ? [{ value: '6h', label: t('timeline.rangeSixHours') }] : []),
		{ value: '1d', label: t('timeline.rangeDay') },
		{ value: '3d', label: t('timeline.rangeThreeDays') },
		{ value: '1w', label: t('timeline.rangeWeek') },
		{ value: '2w', label: t('timeline.rangeTwoWeeks') },
		{ value: '4w', label: t('timeline.rangeFourWeeks') },
	]);

	const dateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short' }));
	const hourLabel = (at: number) => String(new Date(at).getHours()).padStart(2, '0');
	const clockFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
	const timeFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
	const durationFormat = $derived(new Intl.NumberFormat(intlLocale(), { style: 'unit', unit: 'hour', unitDisplay: 'short', maximumFractionDigits: 2 }));
	const numberFormat = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }));

	function ramLabel(ram: number): string {
		return ram >= 1024 ? t('timeline.ramGiB', { value: numberFormat.format(ram / 1024) }) : t('timeline.ramMiB', { value: numberFormat.format(ram) });
	}

	function shownStatus(status: string): boolean {
		return statusHoldsResidentWindow(status) || status === 'completed' || status === 'closed';
	}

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

	function startDrag(event: PointerEvent, residentId: string, gpuIndex?: number): void {
		suppressClick = false;
		preview = null;
		if (event.button !== 0 || event.pointerType === 'touch' || drag) return;
		const target = event.currentTarget as HTMLButtonElement;
		target.setPointerCapture?.(event.pointerId);
		drag = { id: event.pointerId, residentId, gpuIndex, anchorX: event.clientX, anchor: trackTime(target, event.clientX), selection: null };
	}

	function moveDrag(event: PointerEvent): void {
		if (!drag) {
			if (event.pointerType === 'touch') return;
			const at = Math.floor(trackTime(event.currentTarget, event.clientX) / QUARTER_HOUR_MS) * QUARTER_HOUR_MS;
			preview = {
				at,
				x: Math.max(4, Math.min(event.clientX + 12, window.innerWidth - 220)),
				y: Math.max(4, Math.min(event.clientY + 12, window.innerHeight - 90)),
			};
			return;
		}
		if (event.pointerId !== drag.id || (!drag.selection && Math.abs(drag.anchorX - event.clientX) <= 4)) return;
		drag.selection = selectResidentWindow(drag.anchor, trackTime(event.currentTarget, event.clientX), Date.now(), true);
	}

	function finishDrag(event: PointerEvent): void {
		if (!drag || event.pointerId !== drag.id) return;
		moveDrag(event);
		const { selection, residentId, gpuIndex } = drag;
		drag = null;
		if (!selection) return;
		suppressClick = true;
		registerWindow(residentId, selection, gpuIndex);
	}

	function registerWindow(residentId: string, selection: ReservationSelection, gpuIndex?: number): void {
		preview = null;
		const { start, end } = selection;
		const gpuIndices = gpuIndex === undefined ? undefined : [gpuIndex];
		const conflict = residentWindowConflict(reservations, residentId, start, end, undefined, gpuIndices);
		if (start > now + MAX_HORIZON_MS) {
			selectionError = t('error.gpu_reservation_start_too_far');
		} else if (conflict) {
			selectionError = t(`error.${conflict}`);
		} else {
			selectionError = '';
			onregister(residentId, gpuIndices ? { ...selection, gpuIndices } : selection);
		}
	}

	function clickTrack(event: MouseEvent, residentId: string, gpuIndex?: number): void {
		if (event.detail === 0) {
			selectionError = '';
			if (gpuIndex === undefined) onregister(residentId);
			else onregister(residentId, { ...defaultResidentSelection(now), gpuIndices: [gpuIndex] });
		} else if (!suppressClick) {
			const at = trackTime(event.currentTarget, event.clientX);
			registerWindow(residentId, selectResidentWindow(at, at, Date.now(), false), gpuIndex);
		}
		suppressClick = false;
	}

	function laneBlocks(residentId: string, gpuIndex?: number) {
		return reservations
			.filter((row) => row.resident_id === residentId && shownStatus(row.status)
				&& (gpuIndex === undefined || !row.gpu_indices || row.gpu_indices.includes(gpuIndex)))
			.map((row) => ({ row, block: clipBlock(row.starts_at, row.ends_at, view) }))
			.filter((item): item is { row: GpuReservation; block: NonNullable<ReturnType<typeof clipBlock>> } => item.block !== null);
	}

	function reading(metrics: TimelineMetrics | undefined, key: 'gpu_util' | 'gpu_mem' | 'cpu' | 'memory'): number | null {
		return latestValue(metrics?.[key]?.series);
	}
</script>

<section aria-labelledby="gpu-timeline-title" class="min-w-0 space-y-2">
	<div class="flex flex-wrap items-center gap-2.5">
		<h2 id="gpu-timeline-title" class="me-1 text-lg font-semibold text-ink-0">{t('timeline.title')}</h2>
		<div class="flex flex-wrap items-center gap-1" role="group" aria-label={t('timeline.navigation')}>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.previous')} title={t('timeline.previous')} disabled={view.start <= now - historyMs} onclick={() => navigate(-1)}>◀</Button>
			<Button variant="secondary" size="sm" onclick={() => navigate(0)}>{t('timeline.today')}</Button>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.next')} title={t('timeline.next')} disabled={view.end >= now + MAX_HORIZON_MS} onclick={() => navigate(1)}>▶</Button>
		</div>
		<p class="text-sm font-medium tabular-nums text-ink-1">{timeFormat.format(view.start)} ~ {timeFormat.format(view.end)}</p>
		<div class="flex flex-wrap items-center gap-1" role="group" aria-label={t('timeline.zoom')}>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomOut')} title={t('timeline.zoomOut')} disabled={rangeIndex === TIMELINE_RANGES.length - 1} onclick={() => onrange(TIMELINE_RANGES[rangeIndex + 1])}>−</Button>
			<ToggleGroup value={range} options={rangeOptions} onchange={(value) => onrange(value as TimelineRange)} ariaLabel={t('timeline.rangeLabel')} />
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomIn')} title={t('timeline.zoomIn')} disabled={rangeIndex === 0} onclick={() => onrange(TIMELINE_RANGES[rangeIndex - 1])}>+</Button>
		</div>
		<div class="ms-auto flex flex-wrap items-center gap-2">
			{#if canRegister}
				<span data-tour="gpu-booking-open"><Button size="sm" class="register-pill" ariaLabel={t('reserve.title')} disabled={!firstBookableLane} onclick={() => { selectionError = ''; onregister(firstBookableLane?.resident_id); }}>+ {t('reserve.title')}</Button></span>
			{/if}
			{#if refresh}{@render refresh()}{/if}
			{#if onopenkeys}<Button variant="link" size="sm" onclick={onopenkeys}>{t('keys.title')}</Button>{/if}
		</div>
	</div>

	<Alert tone="warning" class="schedule-notice">
		<div><strong>{t('notice.ready')}</strong> {t('notice.prepare')}</div>
		<div><strong>{t('notice.resources')}</strong> {t('notice.lightWork')}</div>
	</Alert>
	{#if latestSample !== undefined}
		<p class="text-xs tabular-nums text-ink-2">{t('timeline.collection', { time: clockFormat.format(latestSample * 1000) })}{stepSeconds > 0 ? ` · ${t('timeline.sampleStep', { seconds: stepSeconds })}` : ''}</p>
	{/if}
	{#if metricsError}<Alert tone="warning">{t('timeline.metricsError')}</Alert>{/if}
	{#if selectionError}<Alert tone="warning">{selectionError}</Alert>{/if}
	<div class="flex flex-wrap items-center gap-x-3 gap-y-2" role="group" aria-label={t('timeline.filters')}>
		{#if viewMode === 'grid'}
			<div class="w-full sm:w-56"><TextInput type="search" bind:value={search} ariaLabel={t('timeline.search')} placeholder={t('timeline.search')} /></div>
			<div class="flex items-center gap-2 text-sm text-ink-2">
				<label class="shrink-0 whitespace-nowrap" for="gpu-timeline-sort">{t('timeline.sort')}</label>
				<div class="w-44">
					<SelectInput id="gpu-timeline-sort" bind:value={sort}>
						<option value="name">{t('timeline.sortName')}</option>
						<option value="gpus">{t('timeline.sortGpu')}</option>
						<option value="bookings">{t('timeline.sortBookings')}</option>
					</SelectInput>
				</div>
			</div>
			<label class="flex min-h-9 items-center gap-1.5 text-sm text-ink-1"><input type="checkbox" bind:checked={bookedOnly} />{t('timeline.bookedOnly')}</label>
			<label class="flex min-h-9 items-center gap-1.5 text-sm text-ink-1"><input type="checkbox" bind:checked={compact} />{t('timeline.compact')}</label>
		{/if}
		{#if list}
			<div class="ms-auto">
				<ToggleGroup value={viewMode} options={[{ value: 'grid', label: t('timeline.gridView') }, { value: 'list', label: t('timeline.listView') }]} onchange={(value) => (viewMode = value)} ariaLabel={t('timeline.view')} />
			</div>
		{/if}
	</div>
	{#if viewMode === 'list' && list}
		{@render list()}
	{:else if lanes.length === 0}
		<p class="text-sm text-ink-2">{t('timeline.empty')}</p>
	{:else if visibleLanes.length === 0}
		<p class="text-sm text-ink-2">{t('timeline.noMatches')}</p>
	{:else}
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2">
			<ul class="flex flex-wrap gap-x-3 gap-y-1">
				<li class="flex items-center gap-1"><span class="legend-swatch legend-booking"></span>{t('timeline.bookingLegend')}</li>
				<li class="flex items-center gap-1"><span class="legend-swatch" style:background="var(--color-chart-1)"></span>{t('timeline.utilLegend')}</li>
				<li class="flex items-center gap-1"><span class="legend-swatch" style:background="var(--color-warm)"></span>{t('timeline.memLegend')}</li>
				<li class="flex items-center gap-1"><span class="legend-now"></span>{t('timeline.now')}</li>
			</ul>
			<p>{canRegister ? t('timeline.interactions') : t('timeline.description')}</p>
		</div>
		<p class="text-xs text-ink-2 md:hidden">{t('timeline.scrollHint')}</p>
		<!-- svelte-ignore a11y_no_noninteractive_tabindex (Keyboard users need to scroll the schedule independently of its booking buttons.) -->
		<div bind:this={scroller} class="timeline-scroll overflow-auto rounded-md border border-line" role="region" aria-label={t('timeline.gridView')} tabindex="0">
			<div class="timeline-grid" class:compact style:--axis-min={range === '1w' || range === '2w' ? '54rem' : '38rem'}>
				<div class="timeline-label axis-label axis-corner">{t('reserve.lane')}</div>
				<div class="lane-summary axis-label axis-corner"></div>
				<div class="axis" aria-hidden="true">
					{#if !ticks[0]?.major && range !== '4w'}<span class="axis-date first-date">{dateFormat.format(view.start)}</span>{/if}
					{#each ticks as tick (tick.at)}
						{#if tick.major}<span class="axis-date" style:left="{percentAt(tick.at, view)}%">{dateFormat.format(tick.at)}</span>{/if}
						{#if range !== '4w'}<span class="axis-tick" style:left="{percentAt(tick.at, view)}%">{hourLabel(tick.at)}</span>{/if}
					{/each}
					{#if nowInView}<span class="axis-now" style:left="{nowPercent}%">{t('timeline.now')} {clockFormat.format(now)}</span>{/if}
				</div>

				{#each visibleLanes as lane (lane.resident_id)}
					{@const series = metricsById.get(lane.resident_id)}
					{@const flavor = flavorById.get(lane.flavor_id ?? '')}
					{@const suffix = residentIpSuffix(lane.floating_ip)}
					<div class="timeline-label lane-label">
						<div class="lane-card">
							<div class="flex items-baseline justify-between gap-2">
								<a class="truncate text-sm font-semibold text-accent underline underline-offset-2" href={residentDetailHref(lane.resident_id)} title={lane.name} onclick={(event) => interceptResidentDetail(event, lane.resident_id, onopendetail)}>{lane.name}</a>
								{#if suffix}<span class="text-xs tabular-nums text-ink-2" title={lane.floating_ip ?? undefined}>{suffix}</span>{/if}
							</div>
							<div class="my-1"><Pill size="xs" tone={lane.ready ? 'success' : lane.status === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(lane.status)}</Pill></div>
							{#if !compact}
								{@render meter(t('timeline.cpu'), reading(series?.metrics, 'cpu'))}
								{@render meter(t('timeline.memory'), reading(series?.metrics, 'memory'))}
								{#if lane.gpu_count === 1}
									{@render meter('GPU', reading(series?.metrics, 'gpu_util'))}
									{@render meter(t('timeline.gpuMem'), reading(series?.metrics, 'gpu_mem'))}
								{/if}
							{/if}
							<div class="mt-1 flex flex-wrap gap-1">
								<Pill size="xs">{gpuLabel(lane)}</Pill>
								{#if !compact && flavor && lane.gpu_count > 0}
									<Pill size="xs">{t('timeline.vcpu', { count: flavor.vcpus })}</Pill>
									<Pill size="xs">{ramLabel(flavor.ram)}</Pill>
								{/if}
							</div>
						</div>
					</div>
					{#if lane.gpu_count > 1}
						<div class="lane-summary"></div>
						<div class="track" aria-hidden="true">{@render gridlines()}</div>
						{#each gpuIndexes(lane.gpu_count) as index (index)}
							<div class="timeline-label gpu-lane-label">GPU {index}</div>
							{@render gpuTrack(lane, series?.gpu_metrics?.[index], index)}
						{/each}
					{:else}
						{@render gpuTrack(lane, series?.metrics)}
					{/if}
				{/each}
			</div>
		</div>
		{#if preview && !drag}
			<div class="preview-tip" style:left="{preview.x}px" style:top="{preview.y}px" aria-hidden="true">
				<strong>{timeFormat.format(preview.at)}–{clockFormat.format(preview.at + 2 * QUARTER_HOUR_MS)}</strong>
				{#if preview.at >= now}<p>{t('timeline.future')}</p>{/if}
				<p>{t('timeline.dragHint')}</p>
			</div>
		{/if}
	{/if}
</section>

{#snippet gridlines()}
	{#each ticks as tick (tick.at)}<span class="track-line" class:track-major={tick.major} style:left="{percentAt(tick.at, view)}%" aria-hidden="true"></span>{/each}
	<span class="track-future" style:left="{Math.min(Math.max(nowPercent, 0), 100)}%" aria-hidden="true"></span>
	{#if nowInView}<span class="track-now" style:left="{nowPercent}%" aria-hidden="true"></span>{/if}
{/snippet}

{#snippet gpuTrack(lane: ResidentInstance, series: TimelineMetrics | undefined, index?: number)}
	{@const system = lane.gpu_count === 0}
	{@const gpuLabel = index === undefined ? 'GPU' : `GPU ${index}`}
	{@const trackName = index === undefined ? lane.name : `${lane.name} · ${gpuLabel}`}
	{@const upper = system ? 'cpu' : 'gpu_util'}
	{@const lower = system ? 'memory' : 'gpu_mem'}
	{@const gpu = reading(series, upper)}
	{@const vram = reading(series, lower)}
	{@const util = sparkline(series?.[upper]?.series ?? [], view, CHART_WIDTH, CHART_HEIGHT, { stepSeconds })}
	{@const mem = sparkline(series?.[lower]?.series ?? [], view, CHART_WIDTH, CHART_HEIGHT, { stepSeconds })}
	<div class="lane-summary flex flex-col justify-center">
		{#if index === undefined && !system}<strong class="text-sm text-ink-0">GPU</strong>{/if}
		<span>{system ? t('timeline.cpu') : t('timeline.use')} {gpu === null && index !== undefined ? t('timeline.metricUnavailable') : formatPercent(gpu)}</span>
		<span>{system ? t('timeline.memory') : t('timeline.gpuMem')} {vram === null && index !== undefined ? t('timeline.metricUnavailable') : formatPercent(vram)}</span>
	</div>
	<div class="track" role="group" aria-label={t('timeline.lane', { name: trackName })}>
		{@render gridlines()}
		<svg class="chart" viewBox="0 0 {CHART_WIDTH} {CHART_HEIGHT}" preserveAspectRatio="none" aria-hidden="true">
			{#each util.area as path}<path d={path} class="area-util" />{/each}
			{#each mem.line as path}<path d={path} class="line-mem" vector-effect="non-scaling-stroke" />{/each}
			{#each util.line as path}<path d={path} class="line-util" vector-effect="non-scaling-stroke" />{/each}
		</svg>
		{#if !series?.[upper]?.series.length && !series?.[lower]?.series.length}
			<p class="no-data">{t('timeline.noMetrics')}</p>
		{/if}
		{#if canRegister && lane.status !== 'removing'}
			<button type="button" class="track-create" aria-haspopup="dialog" aria-label={t('timeline.registerLane', { name: trackName })}
				onpointerdown={(event) => startDrag(event, lane.resident_id, index)} onpointermove={moveDrag} onpointerup={finishDrag}
				onpointerleave={() => (preview = null)} onpointercancel={() => (drag = null)} onlostpointercapture={() => (drag = null)}
				onclick={(event) => clickTrack(event, lane.resident_id, index)}
			></button>
		{/if}
		{#if drag?.residentId === lane.resident_id && drag.gpuIndex === index && drag.selection}
			{@const left = percentAt(drag.selection.start, view)}
			{@const right = percentAt(drag.selection.end, view)}
			<span class="selection" class:selection-taken={residentWindowTaken(reservations, lane.resident_id, drag.selection.start, drag.selection.end, undefined, index === undefined ? undefined : [index])}
				style:left="{left}%" style:width="{right - left}%" aria-hidden="true"></span>
		{/if}
		{#each laneBlocks(lane.resident_id, index) as item (item.row.reservation_id)}
			{@const own = item.row.can_manage}
			{@const who = own ? username || t('timeline.ownReservation') : item.row.booked_by || t('timeline.otherReservation')}
			{@const caption = item.row.note ? `${who} · ${item.row.note}` : who}
			{@const duration = durationFormat.format((Date.parse(item.row.ends_at) - Date.parse(item.row.starts_at)) / HOUR_MS)}
			{@const description = t('timeline.blockLabel', { status: caption, start: timeFormat.format(Date.parse(item.row.starts_at)), end: timeFormat.format(Date.parse(item.row.ends_at)) })}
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
				aria-label={`${description} · ${duration}`}
				title={`${description} · ${duration} · ${statusLabel(item.row.status)}`}
				onclick={() => onselect(item.row.reservation_id)}
			>
				<span class="block-text">{caption}</span>
			</button>
		{/each}
	</div>
{/snippet}

{#snippet meter(label: string, value: number | null)}
	<div class="mini-meter">
		<span>{label}</span>
		{#if value !== null}<meter aria-label={label} min="0" max="100" value={Math.max(0, Math.min(value, 100))}></meter>{:else}<span></span>{/if}
		<span>{formatPercent(value)}</span>
	</div>
{/snippet}

<style>
	.timeline-scroll { max-height: 70dvh; }
	.timeline-grid {
		--lane-width: 12rem;
		--summary-width: 5rem;
		display: grid;
		grid-template-columns: var(--lane-width) var(--summary-width) minmax(var(--axis-min), 1fr);
		min-width: calc(var(--lane-width) + var(--summary-width) + var(--axis-min));
	}
	@media (max-width: 40rem) {
		.timeline-grid { --lane-width: 8.5rem; --summary-width: 3.625rem; }
	}
	.timeline-label, .lane-summary {
		position: sticky;
		z-index: 3;
		min-width: 0;
		border-right: 1px solid var(--color-line);
		border-top: 1px solid var(--color-line);
		background: var(--color-surface-base);
	}
	.timeline-label { left: 0; padding: 0.25rem; }
	.gpu-lane-label { align-content: center; padding-inline-start: 1rem; color: var(--color-ink-1); }
	.lane-summary span { overflow-wrap: anywhere; }
	.lane-summary {
		left: var(--lane-width);
		padding: 0.375rem;
		color: var(--color-ink-2);
		font-size: var(--type-support);
		font-variant-numeric: tabular-nums;
	}
	.lane-card {
		border: 1px solid var(--color-line);
		border-radius: var(--radius-md);
		padding: 0.375rem;
		background: var(--color-surface-raised);
	}
	.mini-meter {
		display: grid;
		grid-template-columns: minmax(2.25rem, auto) minmax(0, 1fr) auto;
		align-items: center;
		column-gap: 0.25rem;
		font-size: var(--type-support);
		line-height: 1.25;
		color: var(--color-ink-2);
		font-variant-numeric: tabular-nums;
	}
	.mini-meter meter { width: 100%; min-width: 0; height: 0.5rem; }
	.axis-corner {
		top: 0;
		z-index: 5;
		align-content: end;
		padding: 0.375rem;
		background: var(--color-surface-sunken);
		color: var(--color-ink-2);
		font-size: var(--type-support);
	}
	.axis {
		position: sticky;
		top: 0;
		z-index: 4;
		height: 2.5rem;
		background: var(--color-surface-sunken);
		border-bottom: 1px solid var(--color-line);
		overflow: hidden;
	}
	.axis-tick, .axis-date {
		position: absolute;
		white-space: nowrap;
		font-variant-numeric: tabular-nums;
	}
	.axis-tick {
		bottom: 0.1875rem;
		padding-inline-start: 0.25rem;
		font-size: var(--type-support);
		color: var(--color-ink-2);
	}
	.axis-date {
		top: 0.25rem;
		padding-inline-start: 0.25rem;
		font-size: var(--type-support);
		color: var(--color-ink-0);
		font-weight: 600;
	}
	.first-date { left: 0; }
	:global(.register-pill) { border-radius: 999px; }
	:global(.schedule-notice) { padding-block: 0.5rem; }
	.preview-tip {
		position: fixed;
		z-index: 5;
		max-width: min(13rem, calc(100vw - 0.5rem));
		padding: 0.375rem 0.5rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-raised);
		color: var(--color-ink-1);
		font-size: var(--type-support);
		pointer-events: none;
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
		min-height: 6.5rem;
		border-top: 1px solid var(--color-line);
		overflow: hidden;
	}
	.compact .track { min-height: 4.25rem; }
	.compact .chart { height: 1.75rem; }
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
		stroke: var(--color-warm);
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
		height: 1.875rem;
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
	.legend-booking { height: 0.625rem; background: var(--color-chart-1); }
	.legend-now { height: 0.75rem; width: 2px; background: var(--color-state-danger); }
	.block {
		position: absolute;
		top: 0.5rem;
		height: 1.875rem;
		min-width: 0.5rem;
		padding: 0 0.5rem;
		border: 1px solid var(--color-line-2);
		border-radius: 0.375rem;
		background: color-mix(in oklab, var(--color-chart-1) 52%, var(--color-surface-base));
		color: var(--color-ink-0);
		font-size: var(--type-support);
		text-align: left;
		overflow: hidden;
		z-index: 1;
		cursor: pointer;
	}
	.block-own {
		background: color-mix(in oklab, var(--color-chart-1) 72%, var(--color-surface-base));
		border-color: color-mix(in oklab, var(--color-chart-1) 65%, transparent);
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
		line-height: 1.75rem;
	}
</style>
