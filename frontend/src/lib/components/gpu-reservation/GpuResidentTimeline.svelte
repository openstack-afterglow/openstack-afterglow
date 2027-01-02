<script lang="ts">
	import { gpuModelAt, gpuModels } from '$lib/utils/residentGpu';
	import { interceptResidentDetail, residentDetailHref } from './residentDetailLink';
	import GpuSpec from './GpuSpec.svelte';
	import ResidentHardwareSpec from './ResidentHardwareSpec.svelte';
	import ResidentGraphLane from './ResidentGraphLane.svelte';
	import { tick, untrack, type Snippet } from 'svelte';
	import { Alert, Button, OverflowMenu, Pill, SelectInput, SlideOver, TextInput, ToggleGroup } from '$lib/components/ui';
	import { mobileViewport } from '$lib/utils/mobileViewport';
	import { REDUCED_MOTION_QUERY } from '$lib/design/tokens';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as tm } from '$lib/i18n/ns/gpu-metrics';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { residentStatusLabel } from '$lib/utils/residentStatus';
	import { quotaBlockedText, quotaCompactText, quotaLevel, quotaUsageText } from '$lib/utils/gpuBookingQuota';
	import type { BookingQuotaUsage, GpuReservation, HistoryLane, HistoryMetricKey, ResidentInstance } from '$lib/types/gpuReservation';
	import type { FlavorOption } from '$lib/types/flavor';
	import {
		HOUR_MS, MAX_HORIZON_MS, RESERVATION_STEP_MS, defaultResidentSelection, residentWindowConflict, residentWindowTaken, selectResidentWindow,
		statusHoldsResidentWindow, type ReservationSelection,
	} from '$lib/utils/gpuReservationWindow';
	import { compareHardware, HARDWARE_SORT_KEYS, type HardwareSortKey, vramSortValues, formatPercent, gpuIndexes, matchesTimelineSpec, timelineHourWidth, timelineTickSize, timelineZoomStart, timelineHistoryResolution, clampTimelineZoom, MAX_TIMELINE_ZOOM, MIN_TIMELINE_ZOOM, timelineTicks, blockWidths, MIN_BLOCK_PX, hiddenLead } from '$lib/utils/gpuTimeline';
	import {
		HISTORY_TILES, RESIDENT_GRAPHS, SHARED_PARTS, formatMeasure, lastValue, laneSeries, missingReason, residentGraph, scaleMax, valueAt, type HistoryTile,
	} from '$lib/utils/residentMetrics';

	interface Props {
		lanes: ResidentInstance[];
		flavors?: FlavorOption[];
		list?: Snippet;
		onlist?: () => void;
		/** The refresh button of the toolbar, and its interval for the menu. */
		refresh?: Snippet;
		refreshInterval?: Snippet;
		/** Starts the tutorial; an entry of the toolbar menu. */
		tutorial?: Snippet;
		/** Shown as a badge in the registration button; null when it could not be read. */
		quota?: BookingQuotaUsage | null;
		mobileHelpExtra?: Snippet;
		serverClockDisplay?: Snippet;
		onopendetail?: (id: string) => void;
		onopenkeys?: () => void;
		/** Measurements of the part of the axis that is in view, and the latest ones. */
		tiles?: ReadonlyMap<number, HistoryTile>;
		readings?: ReadonlyMap<string, HistoryLane>;
		readAt?: number | null;
		metricsError?: boolean;
		reservations: GpuReservation[];
		zoomUser?: string | null;
		graph?: string;
		now: number;
		historyMs: number;
		canRegister: boolean;
		selectedId: string | null;
		statusLabel: (status: string) => string;
		ongraph?: (graph: string) => void;
		/** The visible period changed. Called often while scrolling. */
		onview?: (from: number, to: number) => void;
		onregister: (residentId?: string, selection?: ReservationSelection) => void;
		onselect: (reservationId: string) => void;
	}

	let {
		lanes,
		flavors = [],
		list,
		onlist,
		refresh,
		refreshInterval,
		quota,
		tutorial,
		mobileHelpExtra,
		serverClockDisplay,
		onopenkeys,
		onopendetail,
		tiles = new Map(),
		readings = new Map(),
		readAt = null,
		metricsError = false,
		reservations,
		zoomUser,
		graph: graphKey = 'use',
		now,
		historyMs,
		canRegister,
		selectedId,
		statusLabel,
		ongraph,
		onview,
		onregister,
		onselect,
	}: Props = $props();

	/** Room beyond the first and the last moment, where the axis says why it ends. */
	const EDGE = 144;
	const DAY_MS = 24 * HOUR_MS;
	/** Faint guides between the hours: the finest of these that stays 20px wide or more. */
	const GUIDE_MINUTES = [RESERVATION_STEP_MS / 60_000, 15];
	const GUIDE_MIN_PX = 20;
	const HOLD_MS = 450;
	const HOLD_SLIP_PX = 10;

	interface Target { residentId: string; gpuIndex?: number }

	let scroller = $state<HTMLDivElement>();
	let search = $state('');
	const mobile = $derived(mobileViewport.current);
	let mobileSheet = $state<'filters' | 'help' | null>(null);
	let sort = $state<HardwareSortKey | 'hardware' | 'name' | 'bookings'>('hardware');
	let ascending = $state('desc');
	let bookedOnly = $state(false);
	let compact = $state(false);
	let viewMode = $state('grid');
	let preview = $state<(Target & { at: number; x: number; y: number }) | null>(null);
	let selectionError = $state('');
	let drag = $state<(Target & { id: number; anchorX: number; anchor: number; selection: ReservationSelection | null }) | null>(null);
	let hold: { x: number; y: number; timer: ReturnType<typeof setTimeout> } | null = null;
	/** The time whose values the second column shows; null for the latest ones. */
	let cursor = $state<number | null>(null);

	// The axis covers everything that exists and is only drawn where it is in view. Its start never moves, so neither a
	// refresh nor newly loaded measurements can shift what somebody is looking at.
	const axisStart = untrack(() => Math.floor((now - historyMs) / HOUR_MS) * HOUR_MS);
	const axisEnd = $derived(Math.ceil((now + MAX_HORIZON_MS) / HOUR_MS) * HOUR_MS);
	let scrollerWidth = $state(0);
	let labelWidth = $state(0);
	const trackWidth = $derived(Math.max(0, scrollerWidth - labelWidth));
	const desktopHourWidth = timelineHourWidth(typeof window === 'undefined' ? 0 : window.innerWidth - 570);
	const baseHourWidth = $derived(mobile && scrollerWidth ? scrollerWidth / 6 : desktopHourWidth);
	const zoomStorage = untrack(() => zoomUser ? `afterglow.calendar.zoom.${zoomUser}` : null);
	let desktopZoom = $state(untrack(() => {
		try { return zoomStorage ? clampTimelineZoom(Number(localStorage.getItem(zoomStorage) ?? 1)) : 1; }
		catch { return 1; }
	}));
	let mobileZoom = $state(1);
	const zoom = $derived(mobile ? mobileZoom : desktopZoom);
	const hourWidth = $derived(baseHourWidth * zoom);
	const guideWidth = $derived(GUIDE_MINUTES.map((minutes) => hourWidth * minutes / 60).find((width) => width >= GUIDE_MIN_PX));
	const scale = $derived(hourWidth / HOUR_MS);
	let zoomStart: number | null = null;
	const tickSize = $derived(timelineTickSize(hourWidth));
	const viewSpan = $derived(trackWidth ? trackWidth / scale : DAY_MS);
	const axisWidth = $derived((axisEnd - axisStart) * scale + 2 * EDGE);
	const x = $derived.by(() => {
		const factor = scale;
		return (at: number): number => EDGE + (at - axisStart) * factor;
	});
	let viewStart = $state(untrack(() => now - DAY_MS / 2));
	const viewEnd = $derived(viewStart + viewSpan);
	const firstShown = $derived(Math.max(axisStart, viewStart));
	const lastShown = $derived(Math.min(axisEnd, viewEnd));

	// Drawn in steps of half a view, with a view of reserve on both sides: a movement only redraws when it crosses a step.
	const drawnStep = $derived(Math.floor(viewStart / (viewSpan / 2)));
	const drawnFrom = $derived(Math.max(axisStart, (drawnStep - 2) * (viewSpan / 2)));
	const drawnTo = $derived(Math.min(axisEnd, (drawnStep + 5) * (viewSpan / 2)));
	const ticks = $derived(timelineTicks({ start: drawnFrom, end: drawnTo, now, tick: tickSize }));
	const dates = $derived.by(() => {
		const starts = timelineTicks({ start: Math.max(axisStart - DAY_MS, drawnFrom - 2 * DAY_MS), end: drawnTo + 2 * DAY_MS, now, tick: DAY_MS })
			.filter((item) => item.major).map((item) => item.at);
		return starts.slice(0, -1).flatMap((at, index) => {
			const end = Math.min(axisEnd, starts[index + 1]);
			return end > drawnFrom && at < drawnTo ? [{ at, start: Math.max(axisStart, at), end }] : [];
		});
	});

	function homeStart(): number {
		return now - viewSpan / 2;
	}

	let placedSpan = 0;
	let projecting = false;
	let placement = 0;
	$effect(() => {
		const element = scroller;
		const width = trackWidth;
		const factor = scale;
		if (!element || !width) return;
		untrack(() => {
			cancelAnimationFrame(frame);
			frame = 0;
			const at = zoomStart ?? (placedSpan ? viewStart + (placedSpan - viewSpan) / 2 : homeStart());
			zoomStart = null;
			viewStart = Math.max(axisStart - EDGE / factor, Math.min(axisEnd - viewSpan + EDGE / factor, at));
			placedSpan = viewSpan;
			const left = EDGE + (viewStart - axisStart) * factor;
			const ticket = ++placement;
			projecting = true;
			void tick().then(() => {
				if (ticket !== placement || !element.isConnected) return;
				element.scrollLeft = left;
				projecting = false;
			});
		});
	});

	$effect(() => {
		const element = scroller;
		if (!element) return;
		const mobileLayout = mobile;
		const measure = (): void => {
			const width = element.clientWidth;
			const labels = mobileLayout ? 0 : [...element.querySelectorAll<HTMLElement>('.axis-label')].reduce((sum, cell) => sum + cell.offsetWidth, 0);
			if (width - labels !== trackWidth) projecting = true;
			scrollerWidth = width;
			labelWidth = labels;
		};
		untrack(measure);
		// Once a booking is being drawn on a touch screen, the finger must not scroll any more.
		const keepStill = (event: TouchEvent): void => { if (drag) event.preventDefault(); };
		element.addEventListener('touchmove', keepStill, { passive: false });
		const wheel = (event: WheelEvent): void => {
			if (!event.cancelable) return;
			const step = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? trackWidth : 1;
			if (event.ctrlKey) {
				event.preventDefault();
				changeZoom(zoom * Math.exp(-event.deltaY * step * 0.006), atPointer(event.clientX));
			} else if ((event.altKey || event.shiftKey) && !event.deltaX && event.deltaY) {
				event.preventDefault();
				element.scrollLeft += event.deltaY * step;
			}
		};
		let gestureZoom = 1;
		let gestureAnchor = 0;
		const startGesture = (event: Event): void => {
			event.preventDefault();
			gestureZoom = zoom;
			gestureAnchor = atPointer((event as MouseEvent).clientX);
		};
		const pinch = (event: Event): void => {
			event.preventDefault();
			changeZoom(gestureZoom * (event as Event & { scale: number }).scale, gestureAnchor);
		};
		const endGesture = (event: Event): void => event.preventDefault();
		element.addEventListener('wheel', wheel, { passive: false });
		element.addEventListener('gesturestart', startGesture, { passive: false });
		element.addEventListener('gesturechange', pinch, { passive: false });
		element.addEventListener('gestureend', endGesture, { passive: false });
		const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
		observer?.observe(element);
		return () => {
			element.removeEventListener('touchmove', keepStill);
			element.removeEventListener('wheel', wheel);
			element.removeEventListener('gesturestart', startGesture);
			element.removeEventListener('gesturechange', pinch);
			element.removeEventListener('gestureend', endGesture);
			observer?.disconnect();
		};
	});

	let frame = 0;
	function scrolled(): void {
		preview = null;
		if (frame || projecting) return;
		frame = requestAnimationFrame(() => {
			frame = 0;
			if (scroller && !projecting) viewStart = axisStart + (scroller.scrollLeft - EDGE) / scale;
		});
	}
	$effect(() => () => { cancelAnimationFrame(frame); clearTimeout(hold?.timer); });
	$effect(() => { onview?.(viewStart, viewEnd); });

	function showFrom(at: number): void {
		const start = Math.max(axisStart, Math.min(axisEnd - viewSpan, at));
		const near = Math.abs(start - viewStart) < 3 * viewSpan;
		const still = window.matchMedia?.(REDUCED_MOTION_QUERY)?.matches ?? false;
		scroller?.scrollTo?.({ left: x(start), behavior: near && !still ? 'smooth' : 'instant' });
	}

	function atPointer(clientX: number): number {
		if (!Number.isFinite(clientX)) return trackWidth / 2;
		return Math.max(0, Math.min(trackWidth, clientX - (scroller?.getBoundingClientRect().left ?? 0) - labelWidth));
	}

	function changeZoom(value: number, anchor = trackWidth / 2): void {
		const next = clampTimelineZoom(value);
		if (!scroller || !trackWidth || next === zoom || drag) return;
		const oldScale = baseHourWidth * zoom / HOUR_MS;
		const start = zoomStart ?? (projecting ? viewStart : axisStart + (scroller.scrollLeft - EDGE) / oldScale);
		zoomStart = timelineZoomStart(start, anchor, oldScale, baseHourWidth * next / HOUR_MS);
		preview = null;
		if (mobile) { mobileZoom = next; return; }
		desktopZoom = next;
		try { if (zoomStorage) localStorage.setItem(zoomStorage, String(next)); } catch { /* optional preference */ }
	}

	function navigateToday(): void {
		selectionError = '';
		showFrom(homeStart());
	}

	function scrollKeys(event: KeyboardEvent): void {
		if (event.target !== scroller || event.altKey || event.ctrlKey || event.metaKey) return;
		if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
			showFrom(viewStart + (event.key === 'ArrowLeft' ? -1 : 1) * Math.min(tickSize, viewSpan / 3));
		} else if (event.key === 'Home') navigateToday();
		else if (event.key === '+' || event.key === '=') changeZoom(zoom * 1.4);
		else if (event.key === '-') changeZoom(zoom / 1.4);
		else if (event.key === '0') changeZoom(1);
		else return;
		event.preventDefault();
	}

	const graph = $derived(residentGraph(graphKey));
	/** The distance between two measured values, which is wider when the axis is zoomed out. */
	const graphStep = $derived(HISTORY_TILES[timelineHistoryResolution(viewSpan)].step * 1000);
	const drawnTiles = $derived([...tiles.values()].filter((tile) => tile.end > drawnFrom && tile.start < drawnTo).sort((a, b) => a.start - b.start));
	const unit = $derived.by(() => {
		for (const lane of [...[...tiles.values()].flatMap((tile) => [...tile.lanes.values()]), ...readings.values()]) {
			const devices = [lane.metrics, ...Object.values(lane.gpu_metrics ?? {})];
			const found = devices.flatMap((device) => graph.metrics.map((metric) => device[metric]?.unit)).find(Boolean);
			if (found) return found;
		}
		return '';
	});
	const gpuMax = $derived(scaleMax(drawnTiles, graph, true, unit));
	const machineMax = $derived(scaleMax(drawnTiles, graph, false, unit));

	function measured(residentId: string, metric: HistoryMetricKey, gpu?: number, measureUnit = unit): string {
		const value = cursor === null ? lastValue(laneSeries(readings.get(residentId), metric, gpu)) : valueAt(tiles, residentId, metric, cursor, gpu);
		return formatMeasure(value, measureUnit, intlLocale());
	}

	function setCursor(at: number): void {
		cursor = Math.max(axisStart, Math.min(now - 1, Math.floor(at / graphStep) * graphStep));
	}

	function clickAxis(event: MouseEvent & { currentTarget: HTMLElement }): void {
		if (event.detail > 0) setCursor(axisStart + (event.clientX - event.currentTarget.getBoundingClientRect().left - EDGE) / scale);
	}

	function moveCursor(event: KeyboardEvent): void {
		const from = cursor ?? Math.min(now, viewEnd);
		const targets: Record<string, number> = {
			ArrowLeft: from - graphStep, ArrowRight: from + graphStep, ArrowDown: from - graphStep, ArrowUp: from + graphStep,
			PageDown: from - DAY_MS, PageUp: from + DAY_MS, Home: firstShown + graphStep, End: Math.min(now, lastShown) - 1,
		};
		if (event.key === 'Escape' && cursor !== null) cursor = null;
		else if (event.key in targets) {
			setCursor(targets[event.key]);
			if (cursor! < viewStart || cursor! > viewEnd) showFrom(cursor! - viewSpan / 2);
		} else return;
		event.preventDefault();
	}

	const flavorById = $derived(new Map(flavors.map((flavor) => [flavor.id, flavor])));
	interface Block { row: GpuReservation; left: number; width: number; cutStart: boolean; cutEnd: boolean }
	/** Bookings near the view, with their place on the axis. */
	const blocksByLane = $derived.by(() => {
		const found = new Map<string, Block[]>();
		// A booking just past the drawn part still limits how far a short one before it may be widened.
		const reach = drawnTo + MIN_BLOCK_PX / scale;
		for (const row of reservations) {
			if (!row.resident_id || !shownStatus(row.status)) continue;
			const start = Date.parse(row.starts_at);
			const end = Date.parse(row.ends_at);
			if (!(end > drawnFrom && start < reach && end > start)) continue;
			const from = Math.max(axisStart, start);
			const to = Math.min(axisEnd, end);
			const items = found.get(row.resident_id) ?? [];
			items.push({ row, left: x(from), width: (to - from) * scale, cutStart: from > start, cutEnd: to < end });
			found.set(row.resident_id, items);
		}
		return found;
	});
	/** Bookings of each instance in the visible period, for the filter and the order. */
	const bookingCounts = $derived.by(() => {
		const counts = new Map<string, number>();
		if (!bookedOnly && sort !== 'bookings') return counts;
		for (const [id, items] of blocksByLane) {
			const visible = items.filter(({ row }) => Date.parse(row.starts_at) < viewEnd && Date.parse(row.ends_at) > viewStart).length;
			if (visible) counts.set(id, visible);
		}
		return counts;
	});
	const visibleLanes = $derived.by(() => {
		const visible = lanes.filter((lane) => {
			if (bookedOnly && !bookingCounts.has(lane.resident_id)) return false;
			const spec = computeSpec(lane);
			return matchesTimelineSpec(search, gpuModels(lane), lane.gpu_count, spec, [
				...(spec?.ram_mb != null ? [ramLabel(spec.ram_mb)] : []),
				...(spec?.vcpus != null ? [t('timeline.vcpu', { count: spec.vcpus })] : []),
				...(lane.gpu_count === 0 ? [lane.gpu_profile] : []),
				...(lane.architecture ? [lane.architecture] : []), ...(lane.cpu_model ? [lane.cpu_model] : []),
			], intlLocale());
		});
		const collator = new Intl.Collator(intlLocale(), { numeric: true });
		const specs = new Map(visible.map((lane) => [lane, hardwareSpec(lane)]));
		return visible.sort((a, b) => (sort === 'bookings'
			? (ascending === 'asc' ? 1 : -1) * ((bookingCounts.get(a.resident_id) ?? 0) - (bookingCounts.get(b.resident_id) ?? 0))
			: sort === 'name' ? (ascending === 'asc' ? 1 : -1) * collator.compare(a.name, b.name)
			: compareHardware(specs.get(a)!, specs.get(b)!, sort, ascending === 'asc'))
			|| collator.compare(a.name, b.name) || a.resident_id.localeCompare(b.resident_id));
	});
	const quotaTitle = $derived(quota ? [quotaUsageText(quota.used, quota.limit), quotaBlockedText(quota)].filter(Boolean).join(' ') : quota === null ? t('quota.unavailable') : undefined);
	const firstBookableLane = $derived(visibleLanes.find((lane) => lane.status !== 'removing') ?? lanes.find((lane) => lane.status !== 'removing'));

	const dateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short' }));
	const clockFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
	const timeFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
	const durationFormat = $derived(new Intl.NumberFormat(intlLocale(), { style: 'unit', unit: 'hour', unitDisplay: 'short', maximumFractionDigits: 2 }));
	const numberFormat = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }));

	function computeSpec(lane: ResidentInstance) {
		const flavor = flavorById.get(lane.flavor_id ?? '');
		return lane.hardware ?? (flavor ? { vcpus: flavor.vcpus, ram_mb: flavor.ram } : lane.compute ?? null);
	}

	function hardwareSpec(lane: ResidentInstance) {
		const compute = computeSpec(lane);
		const latest = readings.get(lane.resident_id);
		const measured = gpuIndexes(lane.gpu_count).map((index) => {
			const value = lastValue(laneSeries(latest, 'gpu_mem_total', index))
				?? (lane.gpu_count === 1 ? lastValue(laneSeries(latest, 'gpu_mem_total')) : null);
			return value === null ? null : value / 1024 ** 2;
		});
		const vram = vramSortValues(lane.gpu_count, measured.map((value, index) => lane.memory_kind === 'unified'
			? null : lane.hardware?.gpu_vram_mib?.[index] ?? value));
		return { cpu: compute?.vcpus ?? lane.cpu?.cores ?? null,
			memory: compute?.ram_mb ?? (lane.system_memory_bytes ? lane.system_memory_bytes / 1024 ** 2 : null),
			gpus: lane.gpu_count, ...vram,
			totalVram: vram.totalVram ?? (lane.memory_kind === 'dedicated' && lane.dedicated_vram_bytes != null ? lane.dedicated_vram_bytes / 1024 ** 2 : null) };
	}

	function ramLabel(ram: number): string {
		return ram >= 1024 ? t('timeline.ramGiB', { value: numberFormat.format(ram / 1024) }) : t('timeline.ramMiB', { value: numberFormat.format(ram) });
	}

	function shownStatus(status: string): boolean {
		return statusHoldsResidentWindow(status) || status === 'completed' || status === 'closed' || status === 'cancelled';
	}

	function trackTime(target: EventTarget | null, clientX: number): number {
		const bounds = (target as HTMLElement).getBoundingClientRect();
		return axisStart + Math.min(axisEnd - axisStart, Math.max(0, (clientX - bounds.left) / scale));
	}

	/**
	 * Drag horizontally to select a booking. Touch must first hold still; an ordinary swipe scrolls.
	 */
	function startDrag(event: PointerEvent, target: Target): void {
		preview = null;
		endHold();
		if (event.button !== 0 || event.ctrlKey || !event.isPrimary || drag) return;
		const track = event.currentTarget as HTMLElement;
		const { pointerId, clientX, clientY } = event;
		const begin = (): void => {
			track.setPointerCapture?.(pointerId);
			drag = { ...target, id: pointerId, anchorX: clientX, anchor: trackTime(track, clientX), selection: null };
		};
		if (event.pointerType !== 'touch') {
			begin();
			return;
		}
		hold = { x: clientX, y: clientY, timer: setTimeout(() => {
			hold = null;
			begin();
			navigator.vibrate?.(15);
		}, HOLD_MS) };
	}

	function endHold(): void {
		clearTimeout(hold?.timer);
		hold = null;
	}

	function moveDrag(event: PointerEvent, target: Target): void {
		if (hold && Math.hypot(event.clientX - hold.x, event.clientY - hold.y) > HOLD_SLIP_PX) endHold();
		if (!drag) {
			if (event.pointerType === 'touch') return;
			const at = Math.floor(trackTime(event.currentTarget, event.clientX) / RESERVATION_STEP_MS) * RESERVATION_STEP_MS;
			preview = {
				...target,
				at,
				x: Math.max(4, Math.min(event.clientX + 12, window.innerWidth - 220)),
				y: Math.max(4, Math.min(event.clientY + 12, window.innerHeight - 130)),
			};
			return;
		}
		if (event.pointerId !== drag.id) return;
		const at = trackTime(event.currentTarget, event.clientX);
		const earliest = Math.ceil(Date.now() / RESERVATION_STEP_MS);
		const slot = (time: number) => Math.max(earliest, Math.round(time / RESERVATION_STEP_MS));
		drag.selection = Math.abs(drag.anchorX - event.clientX) >= 8 && slot(at) !== slot(drag.anchor)
			? selectResidentWindow(drag.anchor, at, Date.now(), true) : null;
	}

	function finishDrag(event: PointerEvent, target: Target): void {
		endHold();
		if (!drag || event.pointerId !== drag.id) return;
		moveDrag(event, target);
		const { selection, residentId, gpuIndex } = drag;
		drag = null;
		if (!selection) return;
		registerWindow(residentId, selection, gpuIndex);
	}

	function cancelDrag(): void {
		endHold();
		drag = null;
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

	function activateTrack(event: MouseEvent, { residentId, gpuIndex }: Target): void {
		// Keyboard and assistive technology synthesize an activation without a pointer count.
		if (event.detail !== 0) return;
		selectionError = '';
		if (gpuIndex === undefined) onregister(residentId);
		else onregister(residentId, { ...defaultResidentSelection(now), gpuIndices: [gpuIndex] });
	}

	function laneBlocks(residentId: string, gpuIndex?: number): Block[] {
		const items = (blocksByLane.get(residentId) ?? []).filter(({ row }) => gpuIndex === undefined || !row.gpu_indices || row.gpu_indices.includes(gpuIndex));
		const widths = blockWidths(items, [x(now), x(axisEnd)]);
		return items.map((item, index) => ({ ...item, width: widths[index] }));
	}

	function reading(residentId: string, metric: HistoryMetricKey): number | null {
		return lastValue(readings.get(residentId)?.metrics[metric]);
	}
</script>

{#snippet registerButton()}
	{#if canRegister}
		<span class="toolbar-item" data-tour="gpu-booking-open"><Button size="sm" ariaLabel={t('reserve.title')} title={quotaTitle} disabled={!firstBookableLane} onclick={() => { selectionError = ''; onregister(firstBookableLane?.resident_id); }}>
			+ {t('reserve.title')}
			{#if quota}<span class="quota-badge" data-quota-level={quotaLevel(quota)}>{#if quotaLevel(quota) !== 'normal'}{quotaLevel(quota) === 'full' ? '⛔' : '⚠'} {/if}{numberFormat.format(quota.used)}/{numberFormat.format(quota.limit)}</span>{/if}
		</Button></span>
		{#if quota}<span class="sr-only" aria-live="polite">{quotaCompactText(quota)}</span>{/if}
	{/if}
{/snippet}

{#snippet zoomButtons()}
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomOut')} title={t('timeline.zoomOut')} disabled={zoom <= MIN_TIMELINE_ZOOM} onclick={() => changeZoom(zoom / 1.4)}>−</Button>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomReset')} title={t('timeline.zoomReset')} onclick={() => changeZoom(1)}>{numberFormat.format(Math.round(zoom * 100))}%</Button>
			<Button variant="secondary" size="sm" ariaLabel={t('timeline.zoomIn')} title={t('timeline.zoomIn')} disabled={zoom >= MAX_TIMELINE_ZOOM} onclick={() => changeZoom(zoom * 1.4)}>+</Button>
{/snippet}

{#snippet graphSelect(id: string)}
	<SelectInput {id} ariaLabel={tm('graph.label')} value={graph.key} onchange={(event) => ongraph?.((event.currentTarget as HTMLSelectElement).value)}>
		{#each ['gpu', 'machine'] as scope (scope)}
			<optgroup label={tm(`graph.${scope as 'gpu' | 'machine'}`)}>
				{#each RESIDENT_GRAPHS.filter((item) => item.scope === scope) as item (item.key)}<option value={item.key}>{tm(`graph.${item.key}`)}</option>{/each}
			</optgroup>
		{/each}
	</SelectInput>
{/snippet}

{#snippet searchField()}
	<TextInput type="search" bind:value={search} ariaLabel={t('timeline.search')} placeholder={t('timeline.search')} />
{/snippet}

{#snippet viewOptions()}
	<div class="menu-field">
		<label for="gpu-timeline-sort">{t('timeline.sort')}</label>
		<SelectInput id="gpu-timeline-sort" bind:value={sort}>
			<option value="hardware">{t('timeline.sortHardware')}</option>
			{#each HARDWARE_SORT_KEYS as key}<option value={key}>{t(`timeline.hardware.${key}`)}</option>{/each}
			<option value="name">{t('timeline.sortName')}</option>
			<option value="bookings">{t('timeline.sortBookings')}</option>
		</SelectInput>
		<SelectInput ariaLabel={t('timeline.sortDirection')} bind:value={ascending}>
			<option value="desc">{t('timeline.sortDescending')}</option>
			<option value="asc">{t('timeline.sortAscending')}</option>
		</SelectInput>
	</div>
	<label class="menu-check"><input type="checkbox" bind:checked={bookedOnly} />{t('timeline.bookedOnly')}</label>
	<label class="menu-check"><input type="checkbox" bind:checked={compact} />{t('timeline.compact')}</label>
{/snippet}

{#snippet viewSwitch()}
	{#if list}
		<ToggleGroup value={viewMode} options={[{ value: 'grid', label: t('timeline.gridView') }, { value: 'list', label: t('timeline.listView') }]} onchange={(value) => { viewMode = value; if (value === 'list') onlist?.(); }} ariaLabel={t('timeline.view')} />
	{/if}
{/snippet}

{#snippet moreMenu()}
	{#if !mobile || onopenkeys || tutorial || refreshInterval}
		<OverflowMenu class="timeline-menu">
			{#snippet children(close)}
				{#if !mobile}
					{#if viewMode === 'grid'}
						<div class="menu-folded menu-folded-zoom" role="group" aria-label={t('timeline.navigation')}>{@render zoomButtons()}</div>
						<div class="menu-folded menu-folded-search">{@render searchField()}</div>
						<div class="menu-folded menu-folded-graph"><div class="menu-field"><label for="gpu-timeline-graph-menu">{tm('graph.label')}</label>{@render graphSelect('gpu-timeline-graph-menu')}</div></div>
						<div class="menu-section" role="group" aria-label={t('timeline.viewOptions')}>{@render viewOptions()}</div>
					{/if}
				{:else}
					<Button variant="ghost" size="sm" onclick={() => { close(); mobileSheet = 'help'; }}>{t('timeline.mobileHelp')}</Button>
				{/if}
				{#if refreshInterval}<div class="menu-section"><div class="menu-field"><span aria-hidden="true">{tc('autoRefresh.label')}</span>{@render refreshInterval()}</div></div>{/if}
				{#if onopenkeys}<Button variant="ghost" size="sm" onclick={() => { close(); onopenkeys?.(); }}>{t('keys.title')}</Button>{/if}
				{#if tutorial}{@render tutorial()}{/if}
			{/snippet}
		</OverflowMenu>
	{/if}
{/snippet}

<section aria-labelledby="gpu-timeline-title" class="min-w-0 space-y-2">
	{#if mobile}
		<div class="mobile-toolbar">
			<div class="mobile-toolbar-heading">
				<h2 id="gpu-timeline-title" class="text-base font-semibold text-ink-0">{t('timeline.title')}</h2>
				{#if serverClockDisplay}{@render serverClockDisplay()}{:else}
					<p class="text-xs tabular-nums text-ink-2" title={`${timeFormat.format(firstShown)} ~ ${timeFormat.format(lastShown)}`}>{clockFormat.format(firstShown)} ~ {clockFormat.format(lastShown)}</p>
				{/if}
			</div>
			<div class="mobile-toolbar-actions">
				<Button variant="secondary" size="sm" onclick={navigateToday}>{t('timeline.today')}</Button>
				<Button variant="secondary" size="sm" onclick={() => (mobileSheet = 'filters')}>{tc('table.filters')}</Button>
				<div class="toolbar-end">
					{@render registerButton()}
					{@render moreMenu()}
				</div>
			</div>
		</div>
	{:else}
	<div class="timeline-toolbar">
		<h2 id="gpu-timeline-title" class="sr-only">{t('timeline.title')}</h2>
		<div class="toolbar-row">
			<div class="toolbar-group" role="group" aria-label={t('timeline.navigation')}>
				<Button variant="secondary" size="sm" onclick={navigateToday}>{t('timeline.today')}</Button>
				{#if viewMode === 'grid'}<span class="toolbar-zoom">{@render zoomButtons()}</span>{/if}
			</div>
			{#if serverClockDisplay}{@render serverClockDisplay()}{/if}
			<p class="toolbar-range">{timeFormat.format(firstShown)} ~ {timeFormat.format(lastShown)}</p>
			{#if viewMode === 'grid'}
				<div class="toolbar-search">{@render searchField()}</div>
				<div class="toolbar-graph">{@render graphSelect('gpu-timeline-graph')}</div>
			{/if}
			{@render viewSwitch()}
			<div class="toolbar-end">
				{@render registerButton()}
				{#if refresh}{@render refresh()}{/if}
				{@render moreMenu()}
			</div>
		</div>
	</div>
	{/if}
	{#if metricsError}<Alert tone="warning">{t('timeline.metricsError')}</Alert>{/if}
	{#if selectionError}<Alert tone="warning">{selectionError}</Alert>{/if}

	{#if viewMode === 'list' && list}
		{@render list()}
	{:else if lanes.length === 0}
		<p class="text-sm text-ink-2">{t('timeline.empty')}</p>
	{:else}
		{#if visibleLanes.length === 0}<p class="text-sm text-ink-2">{t('timeline.noMatches')}</p>{/if}
		{#if mobile && cursor !== null}
			<div class="mobile-cursor">{@render cursorStatus()}</div>
		{/if}
		<p id="timeline-zoom-help" class="sr-only">{t('timeline.zoomHint')}</p>
		<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions (Keyboard users need to scroll the schedule independently of its booking buttons.) -->
		<div bind:this={scroller} class="timeline-scroll rounded-md border border-line" role="region" aria-label={t('timeline.gridView')} aria-describedby="timeline-zoom-help" tabindex="0" onscroll={scrolled} onkeydown={scrollKeys}>
			<div class="timeline-grid" class:compact style:--axis-width="{axisWidth}px" style:--visible-width="{scrollerWidth ? `${scrollerWidth}px` : '100vw'}">
				<div class="timeline-label axis-label axis-corner"><time class="visible-date" datetime={new Date(firstShown).toISOString()}>{dateFormat.format(firstShown)}</time>{t('reserve.lane')}</div>
				<div class="lane-summary axis-label axis-corner">{cursor === null ? tm('column.latest') : clockFormat.format(cursor)}</div>
				<div class="axis" role="slider" tabindex="0" aria-label={tm('cursor.label')} aria-valuemin={axisStart} aria-valuemax={now} aria-valuenow={cursor ?? now}
					aria-valuetext={cursor === null ? tm('column.latest') : timeFormat.format(cursor)} onkeydown={moveCursor} onclick={clickAxis}>
					<span class="axis-edge" style:left="0" style:width="{EDGE}px">{tm('edge.start')}</span>
					<span class="axis-edge" style:right="0" style:width="{EDGE}px">{tm('edge.end')}</span>
					{#each dates as day (day.at)}
						<span class="axis-day" style:left="{x(day.start)}px" style:width="{(day.end - day.start) * scale}px"><span class="axis-date">{dateFormat.format(day.at)}</span></span>
					{/each}
					{#each ticks as item (item.at)}
						<time class="axis-tick" class:axis-midnight={item.major} datetime={new Date(item.at).toISOString()} style:left="{x(item.at)}px" style:width="{tickSize * scale}px">{tickSize >= DAY_MS ? dateFormat.format(item.at) : clockFormat.format(item.at)}</time>
					{/each}
					<span class="axis-now" style:left="{x(now)}px" title="{t('timeline.now')} {clockFormat.format(now)}"></span>
				</div>
				<div class="backdrop" aria-hidden="true">
					<span class="track-edge" style:left="0" style:width="{EDGE}px"></span>
					{#if guideWidth}
						{@const from = Math.floor(drawnFrom / HOUR_MS) * HOUR_MS}
						<span class="track-guides" style:left="{x(from)}px" style:width="{(drawnTo - from) * scale}px" style:background-size="{guideWidth}px 100%"></span>
					{/if}
					{#each ticks as item (item.at)}<span class="track-line" class:track-major={item.major} style:left="{x(item.at)}px"></span>{/each}
					<span class="track-future" style:left="{x(now)}px" style:right="{EDGE}px"></span>
					<span class="track-edge" style:right="0" style:width="{EDGE}px"></span>
				</div>
				<div class="foreground" aria-hidden="true">
					<span class="track-now" style:left="{x(now)}px"></span>
					{#if cursor !== null}<span class="track-cursor" style:left="{x(cursor)}px"></span>{/if}
				</div>

				{#each visibleLanes as lane (lane.resident_id)}
					{@const spec = computeSpec(lane)}
					<div class="timeline-label lane-label">
						<div class="lane-card">
							{#if mobile}
								{@const machineGraph = graph.scope === 'gpu' ? residentGraph('cpu') : graph}
								<div class="mobile-lane-identity">
									<a class="[display:block] text-sm font-semibold text-accent underline underline-offset-2 [overflow-wrap:anywhere]" href={residentDetailHref(lane.resident_id)} onclick={(event) => interceptResidentDetail(event, lane.resident_id, onopendetail)}>{lane.name}</a>
									<div class="my-1"><Pill size="xs" tone={lane.ready ? 'success' : lane.status === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(lane.status)}</Pill></div>
								</div>
								<div class="mobile-lane-spec">
									{#if lane.floating_ip}<span class="[display:block] text-xs tabular-nums text-ink-2 [overflow-wrap:anywhere]">{lane.floating_ip}</span>{/if}
									{@render meter(t('timeline.cpu'), reading(lane.resident_id, 'cpu'), tm('metric.cpuAverage'), spec?.vcpus != null ? `${numberFormat.format(spec.vcpus)} vCPU` : '—')}
									{@render meter(t('timeline.memory'), reading(lane.resident_id, 'memory'), undefined, spec?.ram_mb != null && lane.memory_kind !== 'unified' ? `${numberFormat.format(spec.ram_mb / 1024)} GiB` : '—')}
									{#if lane.gpu_count > 0}
										<p class="mobile-gpu-models text-xs text-ink-2">{gpuModels(lane).map(({ model, count }) => `${model} × ${numberFormat.format(count)}`).join(' · ')}</p>
									{/if}
									<ResidentHardwareSpec hardware={lane} />
									{@render summary(lane.resident_id, undefined, machineGraph.max ?? machineMax, machineGraph)}
								</div>
							{:else}
								<a class="[display:block] text-sm font-semibold text-accent underline underline-offset-2 [overflow-wrap:anywhere]" href={residentDetailHref(lane.resident_id)} onclick={(event) => interceptResidentDetail(event, lane.resident_id, onopendetail)}>{lane.name}</a>
								{#if lane.floating_ip}<span class="[display:block] text-xs tabular-nums text-ink-2 [overflow-wrap:anywhere]">{lane.floating_ip}</span>{/if}
								<div class="my-1"><Pill size="xs" tone={lane.ready ? 'success' : lane.status === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(lane.status)}</Pill></div>
								{@render meter(t('timeline.cpu'), reading(lane.resident_id, 'cpu'), tm('metric.cpuAverage'), spec?.vcpus != null ? `${numberFormat.format(spec.vcpus)} vCPU` : '—')}
								{@render meter(t('timeline.memory'), reading(lane.resident_id, 'memory'), undefined, spec?.ram_mb != null && lane.memory_kind !== 'unified' ? `${numberFormat.format(spec.ram_mb / 1024)} GiB` : '—')}
								{#if lane.gpu_count > 0}<div class="mt-1 flex min-w-0 flex-wrap gap-1"><GpuSpec row={lane} limit={compact ? 1 : 3} /></div>{:else}<ResidentHardwareSpec hardware={lane} />{/if}
							{/if}
						</div>
					</div>
					{@render gpuTrack(lane)}
					{#each gpuIndexes(lane.gpu_count) as index (index)}
						{@const model = gpuModelAt(lane, index, readings.get(lane.resident_id)?.gpu_models)}
						{#if !mobile}<div class="timeline-label gpu-lane-label"><p>GPU {index}</p>{#if model}<p class="gpu-lane-model">{model}</p>{/if}</div>{/if}
						{@render gpuTrack(lane, index)}
					{/each}
				{/each}
			</div>
		</div>
		{#if preview && !drag}
			{@const hoverGraph = preview.gpuIndex === undefined && graph.scope === 'gpu' ? residentGraph('cpu') : graph}
			<div class="preview-tip" style:left="{preview.x}px" style:top="{preview.y}px" aria-hidden="true">
				<strong>{timeFormat.format(preview.at)}</strong>
				{#if preview.at >= now}<p>{t('timeline.future')}</p>
				{:else if hoverGraph.scope === 'gpu' || preview.gpuIndex === undefined}
					{#each hoverGraph.metrics as metric (metric)}
						<p>{tm(`metric.${metric}`)}: {formatMeasure(valueAt(tiles, preview.residentId, metric, preview.at, preview.gpuIndex), hoverGraph.key === 'cpu' ? '%' : unit, intlLocale())}</p>
					{/each}
					{#if hoverGraph.key === 'cpu' && preview.gpuIndex === undefined && readings.get(preview.residentId)?.memory_split}
						{#each SHARED_PARTS as part (part)}
							{@const value = valueAt(tiles, preview.residentId, part, preview.at)}
							<p>{tm(`shared.${part}`)}: {value === null ? tm('shared.unknown') : formatMeasure(value, 'B', intlLocale())}</p>
						{/each}
					{/if}
				{/if}
				<p>{t('timeline.dragHint')}</p>
			</div>
		{/if}
		{#if !mobile}{@render helpText()}{/if}
	{/if}
</section>

{#if mobileSheet === 'filters'}
	<SlideOver open title={tc('table.filtersTitle')} onClose={() => (mobileSheet = null)}>
		<div class="sheet-controls" role="group" aria-label={t('timeline.filters')}>
			{#if viewMode === 'grid'}
				{@render searchField()}
				<div class="menu-field"><label for="gpu-timeline-graph">{tm('graph.label')}</label>{@render graphSelect('gpu-timeline-graph')}</div>
				{@render viewOptions()}
			{/if}
			{@render viewSwitch()}
		</div>
		<div class="sheet-tools flex flex-wrap items-center gap-2" role="group" aria-label={t('timeline.navigation')}>
			{@render zoomButtons()}
			{#if refresh}{@render refresh()}{/if}
		</div>
	</SlideOver>
{:else if mobileSheet === 'help'}
	<SlideOver open title={t('timeline.mobileHelp')} onClose={() => (mobileSheet = null)}>
		<div class="mobile-help space-y-3">
			{#if mobileHelpExtra}<div class="text-sm text-ink-2">{@render mobileHelpExtra()}</div>{/if}
			{@render helpText()}
			<p class="text-xs text-ink-2">{t('timeline.zoomHint')}</p>
		</div>
	</SlideOver>
{/if}

{#snippet cursorStatus()}
			<p role="status" class="tabular-nums">{cursor === null ? tm('cursor.hint') : tm('cursor.showing', { time: timeFormat.format(cursor) })}</p>
			{#if cursor !== null}<Button variant="link" size="sm" onclick={() => (cursor = null)}>{tm('cursor.clear')}</Button>{/if}
{/snippet}

{#snippet helpText()}
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2">
			<ul class="flex flex-wrap gap-x-3 gap-y-1">
				<li class="flex items-center gap-1"><span class="legend-swatch legend-own" aria-hidden="true">✓</span>{t('timeline.ownReservation')}</li>
				<li class="flex items-center gap-1"><span class="legend-swatch legend-booking" aria-hidden="true"></span>{t('timeline.otherReservation')}</li>
				{#each graph.metrics as metric, index (metric)}
					<li class="flex items-center gap-1"><span class="mark" class:mark-second={index === 1}></span>{tm(`metric.${metric}`)}{unit && unit !== '%' && !unit.startsWith('B') ? ` (${unit})` : ''}</li>
				{/each}
				{#if [...readings.values()].some((lane) => lane.memory_split)}
					{#each SHARED_PARTS as part (part)}
						<li class="flex items-center gap-1"><span class="swatch swatch-{part}" aria-hidden="true"></span>{tm(`shared.${part}`)}</li>
					{/each}
				{/if}
				<li class="flex items-center gap-1"><span class="legend-now"></span>{t('timeline.now')}</li>
			</ul>
			<p>{canRegister ? t('timeline.interactions') : t('timeline.description')}</p>
			{#if readAt !== null}<p class="tabular-nums">{t('timeline.collection', { time: clockFormat.format(readAt) })} · {tm('step', { minutes: numberFormat.format(graphStep / 60_000) })}</p>{/if}
		</div>
		<p class="touch-hint text-xs text-ink-2">{canRegister ? tm('hint.touch') : tm('hint.scroll')}</p>
		<div class="flex min-h-9 flex-wrap items-center gap-x-3 text-xs text-ink-2">{@render cursorStatus()}</div>
{/snippet}

{#snippet summary(residentId: string, gpu: number | undefined, max: number, shownGraph = graph, model?: string | null)}
	{@const measureUnit = shownGraph.key === 'cpu' ? '%' : unit}
	<div class="lane-summary" class:inline-summary={mobile} class:gpu-summary={mobile && gpu !== undefined}>
		{#if mobile}
			{#if gpu !== undefined}<strong class="gpu-summary-name">GPU {gpu}{model ? ` · ${model}` : ''}</strong>{/if}
			{#if shownGraph.scope === 'gpu' || gpu === undefined}<span>{cursor === null ? tm('column.latest') : clockFormat.format(cursor)}</span>{/if}
		{/if}
		{#if shownGraph.scope === 'gpu' || gpu === undefined}
			{#each shownGraph.metrics as metric, index (metric)}
				<p class="summary-value" title={tm(`metric.${metric}`)}><span class="mark" class:mark-second={index === 1} aria-hidden="true"></span><span class="sr-only">{tm(`metric.${metric}`)}</span><span>{measured(residentId, metric, gpu, measureUnit)}</span></p>
			{/each}
			{#if shownGraph.key === 'cpu' && gpu === undefined && readings.get(residentId)?.memory_split}
				{#each SHARED_PARTS as part (part)}
					{@const value = measured(residentId, part, undefined, 'B')}
					<p class="summary-value" data-shared={part} title={tm(`shared.${part}`)}><span class="swatch swatch-{part}" aria-hidden="true"></span><span class="sr-only">{tm(`shared.${part}`)}</span><span>{value === '—' ? tm('shared.unknown') : value}</span></p>
				{/each}
			{/if}
			{#if max}<p class="summary-scale">0–{formatMeasure(max, measureUnit, intlLocale())}</p>{/if}
		{:else}<p class="summary-scale">{tm('lane.machineOnly')}</p>{/if}
	</div>
{/snippet}

{#snippet missing(residentId: string, gpu?: number, shownGraph = graph)}
	{@const inView = drawnTiles.filter((tile) => tile.end > viewStart && tile.start < Math.min(now, viewEnd))}
	{@const reason = inView.length ? missingReason(inView, residentId, shownGraph.metrics[0], gpu) : null}
	{#if reason}<p class="no-data"><span>{tm(`missing.${reason}`, { metric: tm(`metric.${shownGraph.metrics[0]}`) })}</span></p>{/if}
{/snippet}

{#snippet gpuTrack(lane: ResidentInstance, index?: number)}
	{@const trackName = index === undefined ? lane.name : `${lane.name} · GPU ${index}`}
	{@const target = { residentId: lane.resident_id, gpuIndex: index }}
	{@const shownGraph = index === undefined && graph.scope === 'gpu' ? residentGraph('cpu') : graph}
	{@const max = shownGraph.scope === 'gpu' ? gpuMax : shownGraph.max ?? machineMax}
	{#if !mobile || index !== undefined}
		{@render summary(lane.resident_id, index, max, shownGraph, mobile && index !== undefined ? gpuModelAt(lane, index, readings.get(lane.resident_id)?.gpu_models) : undefined)}
	{/if}
	<div class="track" class:gpu-track={index !== undefined} role="group" aria-label={t('timeline.lane', { name: trackName })}>
		{#if shownGraph.scope === 'gpu' || index === undefined}
			<ResidentGraphLane tiles={drawnTiles} residentId={lane.resident_id} gpu={index} graph={shownGraph} {max} {now} {x} />
			{@render missing(lane.resident_id, index, shownGraph)}
		{/if}
		{#if canRegister && lane.status !== 'removing'}
			<button type="button" class="track-create" style:left="{EDGE}px" style:right="{EDGE}px" aria-haspopup="dialog" aria-label={t('timeline.registerLane', { name: trackName })}
				onpointerdown={(event) => startDrag(event, target)} onpointermove={(event) => moveDrag(event, target)} onpointerup={(event) => finishDrag(event, target)}
				onpointerleave={() => (preview = null)} onpointercancel={cancelDrag} onlostpointercapture={() => (drag = null)}
				oncontextmenu={(event) => { if (hold || drag) event.preventDefault(); }}
				onclick={(event) => activateTrack(event, target)}
			></button>
		{/if}
		{#if drag?.residentId === lane.resident_id && drag.gpuIndex === index && drag.selection}
			<span class="selection" class:selection-taken={residentWindowTaken(reservations, lane.resident_id, drag.selection.start, drag.selection.end, undefined, index === undefined ? undefined : [index])}
				style:left="{x(drag.selection.start)}px" style:width="{(drag.selection.end - drag.selection.start) * scale}px" aria-hidden="true"></span>
		{/if}
		{#each (index === undefined && lane.gpu_count > 0 ? [] : laneBlocks(lane.resident_id, index)) as item (item.row.reservation_id)}
			{@const own = item.row.can_manage}
			{@const who = own ? t('timeline.ownReservation') : item.row.booked_by || t('timeline.otherReservation')}
			{@const cancelled = item.row.status === 'cancelled'}
			{@const about = item.row.note ? `${who} · ${item.row.note}` : who}
			{@const caption = cancelled ? `${statusLabel('cancelled')} · ${about}` : about}
			{@const duration = durationFormat.format((Date.parse(item.row.ends_at) - Date.parse(item.row.starts_at)) / HOUR_MS)}
			{@const description = t('timeline.blockLabel', { status: caption, start: timeFormat.format(Date.parse(item.row.starts_at)), end: timeFormat.format(Date.parse(item.row.ends_at)) })}
			<button
				type="button"
				class="block"
				class:block-own={own}
				class:block-cancelled={cancelled}
				class:block-narrow={item.width < 24}
				class:block-tiny={item.width < 16}
				class:block-selected={selectedId === item.row.reservation_id}
				class:block-cut-start={item.cutStart}
				class:block-cut-end={item.cutEnd}
				style:left="{item.left}px"
				style:width="{item.width}px"
				aria-pressed={selectedId === item.row.reservation_id}
				aria-haspopup="dialog"
				data-tour={own && item.row.status === 'active' ? 'gpu-booking-own' : undefined}
				aria-label={`${description} · ${duration}`}
				title={`${description} · ${duration} · ${statusLabel(item.row.status)}`}
				onclick={() => onselect(item.row.reservation_id)}
			>
				<span class="block-text" style:margin-left="{hiddenLead(x(viewStart), item.left, item.width)}px">{#if own}<span aria-hidden="true">✓ </span>{/if}{caption}</span>
			</button>
		{/each}
	</div>
{/snippet}

{#snippet meter(label: string, value: number | null, explanation: string | undefined, spec: string)}
	<div class="mini-meter" title={explanation}>
		<span>{label} <span class="whitespace-nowrap">{spec}</span></span>
		{#if value !== null}<meter aria-label={explanation ?? label} min="0" max="100" value={Math.max(0, Math.min(value, 100))}></meter>{:else}<span></span>{/if}
		<span>{formatPercent(value)}</span>
	</div>
{/snippet}

<style>
	/* It scrolls in both directions itself, so that the dates and both label columns can stay in view. */
	/* The rest of the window below the header, the tabs and the toolbar. */
	.timeline-scroll { max-height: max(24rem, calc(100dvh - 22.5rem)); overflow: auto; overscroll-behavior-x: contain; overflow-anchor: none; }
	/* The graph fills whatever height a lane has; these are only the smallest heights. */
	.timeline-scroll:focus-visible { outline: 2px solid var(--color-accent); outline-offset: 2px; }
	.timeline-grid {
		--lane-width: 15rem;
		--summary-width: 5.5rem;
		--labels: calc(var(--lane-width) + var(--summary-width));
		position: relative;
		display: grid;
		grid-template-columns: var(--lane-width) var(--summary-width) var(--axis-width);
		width: calc(var(--labels) + var(--axis-width));
	}

	.touch-hint { display: none; }
	@media (pointer: coarse) { .touch-hint { display: block; } }
	.gpu-lane-label { align-content: center; padding-inline: 1rem 0.375rem; color: var(--color-ink-1); }
	.gpu-lane-model { color: var(--color-ink-2); font-size: var(--type-support); line-height: 1.35; overflow-wrap: anywhere; }
	.lane-label { overflow: hidden; }
	.lane-summary { display: flex; flex-direction: column; justify-content: center; gap: 0.125rem; }
	.summary-value { display: flex; align-items: center; gap: 0.25rem; color: var(--color-ink-0); overflow-wrap: anywhere; }
	.summary-scale { color: var(--color-ink-2); font-size: var(--type-identifier); overflow-wrap: anywhere; }
	/* A continuous and a dashed line: the colour is never the only difference. */
	.mark { flex: none; width: 0.875rem; border-top: 0.1875rem solid var(--color-chart-1); }
	.swatch { flex: none; width: 0.875rem; height: 0.625rem; border: 1px solid var(--color-line-2); }
	.swatch-shared_gpu { background: color-mix(in oklab, var(--color-chart-2) 55%, transparent); }
	.swatch-shared_system { background: color-mix(in oklab, var(--color-chart-3) 40%, transparent); }
	.mark-second { border-top: 0.1875rem dashed var(--color-warm); }
	.axis-label.axis-corner {
		top: 0;
		z-index: 6;
		align-content: end;
		justify-content: end;
		padding: 0.375rem;
		background: var(--color-surface-sunken);
		color: var(--color-ink-2);
		font-size: var(--type-support);
	}
	.axis {
		position: sticky;
		top: 0;
		z-index: 4;
		height: 2.75rem;
		overflow: clip;
		background: var(--color-surface-sunken);
		border-bottom: 1px solid var(--color-line);
		cursor: pointer;
		user-select: none;
	}
	.axis:focus-visible { box-shadow: inset 0 0 0 2px var(--color-accent); outline: none; }
	.axis-day { position: absolute; top: 0.25rem; white-space: nowrap; }
	.axis-date {
		position: sticky;
		left: var(--labels);
		display: inline-block;
		max-width: 100%;
		overflow: hidden;
		padding-inline: 0.25rem;
		font-size: var(--type-support);
		font-weight: 600;
		color: var(--color-ink-0);
		font-variant-numeric: tabular-nums;
	}
	.axis-tick {
		position: absolute;
		bottom: 0.1875rem;
		padding-inline-start: 0.25rem;
		border-inline-start: 1px solid var(--color-line);
		font-size: var(--type-support);
		color: var(--color-ink-2);
		font-variant-numeric: tabular-nums;
	}
	.axis-edge { position: absolute; bottom: 0.1875rem; padding-inline: 0.375rem; font-size: var(--type-identifier); line-height: 1.2; color: var(--color-ink-2); }
	.track { position: relative; min-height: 4.5rem; border-top: 1px solid var(--color-line); overflow: clip; }
	.track.gpu-track { min-height: 3.5rem; }
	.gpu-track .block, .gpu-track .selection { top: 0.1875rem; }
	@media (pointer: coarse) {
		.track.gpu-track { min-height: 4rem; }
		.track .block, .track .selection { height: var(--control-touch-height); }
	}
	.backdrop, .foreground { position: absolute; top: 2.75rem; bottom: 0; left: var(--labels); width: var(--axis-width); pointer-events: none; }
	.foreground { z-index: 2; }
	.backdrop > *, .foreground > * { position: absolute; top: 0; bottom: 0; }
	.track-line { width: 1px; background: color-mix(in oklab, var(--color-line) 70%, transparent); }
	.track-guides { background-image: linear-gradient(90deg, color-mix(in oklab, var(--color-line) 40%, transparent) 1px, transparent 1px); background-repeat: repeat-x; }
	.track-major { background: var(--color-line-2); }
	.track-future { background: color-mix(in oklab, var(--color-surface-sunken) 55%, transparent); }
	.track-edge { background: repeating-linear-gradient(135deg, var(--color-surface-sunken) 0 0.375rem, var(--color-line) 0.375rem 0.4375rem); }
	.track-now { width: 2px; margin-left: -1px; background: var(--color-state-danger); }
	.track-cursor { width: 0; border-left: 2px dotted var(--color-ink-0); }
	.no-data { position: absolute; inset: auto 0 0.5rem; font-size: var(--type-support); color: var(--color-ink-2); pointer-events: none; }
	.no-data span { position: sticky; left: calc(var(--labels) + 0.5rem); display: inline-block; max-width: 24rem; padding-inline: 0.25rem; background: var(--color-surface-base); }
	.track-create { position: absolute; top: 0; bottom: 0; cursor: crosshair; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
	.timeline-label, .lane-summary {
		position: sticky;
		z-index: 3;
		min-width: 0;
		border-right: 1px solid var(--color-line);
		border-top: 1px solid var(--color-line);
		background: var(--color-surface-base);
	}
	.timeline-label { left: 0; padding: 0.25rem; }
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
	/* One row of whole controls. The container, not the window, decides what moves into the menu:
	   the period first, then zoom, search and the graph choice. Nothing here ever scrolls. */
	.timeline-toolbar, .mobile-toolbar { container: gpu-toolbar / inline-size; position: relative; z-index: 9; }
	.toolbar-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
	.toolbar-group, .toolbar-zoom { display: flex; flex: none; align-items: center; gap: 0.25rem; }
	.toolbar-item { display: inline-flex; flex: none; }
	.toolbar-end { display: flex; flex: none; align-items: center; gap: 0.5rem; margin-inline-start: auto; }
	.toolbar-range { flex: none; color: var(--color-ink-1); font-size: var(--type-body); font-weight: 500; font-variant-numeric: tabular-nums; white-space: nowrap; }
	.toolbar-search { flex: 1 1 11rem; min-width: 11rem; max-width: 18rem; }
	.toolbar-search :global(input) { text-overflow: ellipsis; }
	.toolbar-graph { flex: none; }
	.toolbar-graph :global(select) { width: auto; }
	.quota-badge { padding: 0.0625rem 0.375rem; border-radius: 999px; background: color-mix(in oklab, currentColor 16%, transparent); font-size: var(--type-support); font-variant-numeric: tabular-nums; }
	.menu-section, .sheet-controls { display: flex; flex-direction: column; gap: 0.5rem; }
	.menu-section { padding-block-end: 0.5rem; margin-block-end: 0.25rem; border-block-end: 1px solid var(--color-line); }
	.menu-field { display: grid; grid-template-columns: minmax(6rem, auto) minmax(0, 1fr); align-items: center; gap: 0.5rem; color: var(--color-ink-2); font-size: var(--type-body); white-space: nowrap; }
	.menu-field > :global(select:nth-of-type(2)) { grid-column: 2; }
	.menu-check { display: flex; align-items: center; gap: 0.5rem; min-height: var(--control-height); color: var(--color-ink-1); font-size: var(--type-body); }
	:global(.timeline-menu) { width: min(22rem, calc(100vw - 1rem)); }
	.menu-folded { display: none; }
	@container gpu-toolbar (width < 88rem) { .toolbar-range { display: none; } }
	@container gpu-toolbar (width < 66rem) {
		.toolbar-zoom { display: none; }
		.menu-folded-zoom { display: flex; gap: 0.25rem; }
	}
	@container gpu-toolbar (width < 56rem) {
		.toolbar-search { display: none; }
		.menu-folded-search { display: block; }
	}
	@container gpu-toolbar (width < 44rem) {
		.toolbar-graph { display: none; }
		.menu-folded-graph { display: block; }
	}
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
	.axis-now { position: absolute; bottom: 0; width: 2px; height: 0.25rem; background: var(--color-state-danger); }
	.visible-date { display: block; font-weight: 600; color: var(--color-ink-0); }
	.axis-midnight { border-inline-start-color: var(--color-line-2); }
	.track-create:focus-visible {
		outline: 2px solid var(--color-accent);
		outline-offset: -2px;
	}
	.selection {
		box-sizing: border-box;
		position: absolute;
		top: 0.5rem;
		height: 1.875rem;
		background: color-mix(in oklab, var(--color-accent) 30%, transparent);
		/* An outline takes no room: the preview is as wide as the time, however short. */
		outline: 1px dashed var(--color-accent);
		outline-offset: -1px;
		border-radius: 0.375rem;
		pointer-events: none;
	}
	.selection-taken {
		background: color-mix(in oklab, var(--color-state-danger) 30%, transparent);
		outline-color: var(--color-state-danger);
	}
	.legend-swatch {
		display: inline-block;
		width: 0.75rem;
		height: 0.25rem;
		border-radius: 999px;
	}
	.legend-booking { height: 0.625rem; background: var(--color-line-2); }
	.legend-own { width: auto; height: auto; padding-inline: 0.25rem; font-weight: 700; color: var(--color-ink-0); background: color-mix(in oklab, var(--color-accent) 24%, var(--color-surface-base)); }
	.legend-now { height: 0.75rem; width: 2px; background: var(--color-state-danger); }
	.block {
		box-sizing: border-box;
		position: absolute;
		top: 0.5rem;
		height: 1.875rem;
		/* The width comes from blockWidths alone: a minimum here would reach into the next booking. */
		min-width: 0;
		padding: 0 0.5rem;
		border: 1px solid var(--color-line-2);
		border-radius: 0.375rem;
		background: var(--color-surface-sunken);
		color: var(--color-ink-0);
		font-size: var(--type-support);
		text-align: left;
		overflow: hidden;
		z-index: 1;
		cursor: pointer;
	}
	.block-own {
		background: color-mix(in oklab, var(--color-accent) 24%, var(--color-surface-base));
		border-color: var(--color-accent);
		border-inline-start-width: 0.1875rem;
		color: var(--color-ink-0);
		font-weight: 600;
	}
	.block-selected {
		outline: 2px solid var(--color-accent);
		outline-offset: 1px;
	}
	/* It was in use until its end, and then given back. */
	.block-cancelled { border-style: dashed; color: var(--color-ink-1); }
	.block:focus-visible {
		outline: 2px solid var(--color-accent);
		outline-offset: 2px;
		z-index: 2;
	}
	/* Padding and borders set a floor to the width of a box, so a short booking draws its edge inside itself. */
	.block.block-narrow {
		padding-inline: 0;
		border-width: 0;
		border-radius: 0.125rem;
		box-shadow: inset 0 0 0 1px var(--color-line-2);
	}
	.block.block-narrow.block-own { box-shadow: inset 0.1875rem 0 0 var(--color-accent), inset 0 0 0 1px var(--color-accent); }
	.block-tiny .block-text { visibility: hidden; }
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
		text-align: left;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		line-height: 1.75rem;
	}
	@media (width < 48rem) {
		.timeline-grid { --labels: 0px; grid-template-columns: var(--axis-width); }
		.axis-label { display: none; }
		.timeline-scroll { max-height: none; }
		.mobile-toolbar {
			position: sticky;
			top: 0; /* The dashboard scrollport already reserves the app header. */
			padding-block: 0.375rem;
			background: var(--color-surface-base);
			border-bottom: 1px solid var(--color-line);
		}
		.mobile-toolbar-heading, .mobile-toolbar-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem; }
		.mobile-toolbar-heading { justify-content: space-between; margin-bottom: 0.25rem; padding-inline: 0.25rem; }
		.mobile-toolbar-actions :global(button), .mobile-help :global(button), .mobile-cursor :global(button),
		.sheet-tools :global(button), .sheet-controls :global(button), .sheet-controls :global(select), .sheet-controls :global(input[type=search]) {
			min-height: var(--control-touch-height);
			min-width: var(--control-touch-height);
		}
		.mobile-cursor { display: flex; align-items: center; flex-wrap: wrap; gap: 0.5rem; color: var(--color-ink-2); font-size: var(--type-support); }
		.mobile-help .touch-hint { display: block; }
		.menu-check { min-height: var(--control-touch-height); }
		.lane-label, .gpu-summary { width: var(--visible-width); border-right: 0; }
		.lane-label { padding: 0; }
		.lane-card { border: 0; border-radius: 0; padding: 0 0.625rem 0.375rem; }
		.mobile-lane-identity { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
		.mobile-lane-identity > a { flex: 1; min-width: 0; display: flex; align-items: center; min-height: var(--control-touch-height); word-break: normal; overflow-wrap: normal; white-space: nowrap; overflow-x: auto; }
		.mobile-lane-spec { display: flex; flex-wrap: wrap; align-items: center; gap: 0.125rem 0.625rem; }
		.mobile-lane-spec .mini-meter { display: flex; }
		.mobile-lane-spec .mini-meter meter { display: none; }
		.mobile-lane-spec .inline-summary { flex-basis: 100%; }
		.mobile-gpu-models { overflow-wrap: anywhere; }
		.inline-summary { flex-direction: row; flex-wrap: wrap; align-items: baseline; justify-content: flex-start; gap: 0.25rem 0.5rem; }
		.lane-card .inline-summary { position: static; border: 0; padding: 0.25rem 0 0; background: transparent; }
		.gpu-summary { left: 0; padding: 0.25rem 0.625rem; }
		.gpu-summary-name { color: var(--color-ink-1); font-weight: 600; }
		.track:not(.gpu-track) { min-height: 3.25rem; }
		.track .block, .track .selection { height: var(--control-touch-height); }
		.track.gpu-track { min-height: 3.25rem; }
		.no-data span { max-width: calc(var(--visible-width) - 1rem); }
		.axis-tick { white-space: nowrap; }

	}
</style>
