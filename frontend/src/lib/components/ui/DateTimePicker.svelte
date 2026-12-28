<script module lang="ts">
	/** Local wall-clock minute, `YYYY-MM-DDTHH:mm`; equal-length strings sort chronologically. */
	export type LocalDateTime = string;
</script>

<script lang="ts">
	import { tick } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	interface Props {
		id: string;
		value: LocalDateTime;
		/** Earliest selectable minute (inclusive). */
		min?: LocalDateTime;
		/** Latest selectable minute (inclusive). */
		max?: LocalDateTime;
		onchange: (value: LocalDateTime) => void;
		ariaLabel: string;
		ariaDescribedby?: string;
		/** Marks the frame as failing validation; the owner announces the error through `ariaDescribedby`. */
		invalid?: boolean;
		disabled?: boolean;
		/** Offer only every n-th minute, counted from the full hour; a value off that grid stays as it is. */
		minuteStep?: number;
	}

	let { id, value, min, max, onchange, ariaLabel, ariaDescribedby, invalid = false, disabled = false, minuteStep = 1 }: Props = $props();

	const pad = (n: number) => String(n).padStart(2, '0');
	const dayKey = (y: number, m: number, d: number) => `${y}-${pad(m + 1)}-${pad(d)}`;
	const HOURS = Array.from({ length: 24 }, (_, h) => h);
	const MINUTES = $derived(Array.from({ length: Math.ceil(60 / minuteStep) }, (_, m) => m * minuteStep));

	function parts(local: LocalDateTime | undefined) {
		const match = local?.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/);
		return match ? { y: +match[1], m: +match[2] - 1, d: +match[3], h: +match[4], min: +match[5] } : null;
	}
	/** Clamp into the inclusive range; an empty range keeps the lower bound so the bound stays visible. */
	function clamp(local: LocalDateTime) {
		if (max && local > max) local = onStep(max, -1);
		if (min && local < min) local = onStep(min, 1);
		return local;
	}
	/** A bound moved inwards to the next offered minute. */
	function onStep(local: LocalDateTime, direction: 1 | -1) {
		const at = parts(local);
		if (!at || at.min % minuteStep === 0) return local;
		const minute = (direction > 0 ? Math.ceil(at.min / minuteStep) : Math.floor(at.min / minuteStep)) * minuteStep;
		const moved = new Date(at.y, at.m, at.d, at.h, minute);
		return `${dayKey(moved.getFullYear(), moved.getMonth(), moved.getDate())}T${pad(moved.getHours())}:${pad(moved.getMinutes())}`;
	}

	const selected = $derived(parts(value));
	const now = new Date();
	let viewYear = $state(now.getFullYear());
	let viewMonth = $state(now.getMonth());
	// Follow the selected (or earliest selectable) month whenever the value changes from outside.
	$effect(() => {
		const shown = selected ?? parts(min);
		if (!shown) return;
		viewYear = shown.y;
		viewMonth = shown.m;
	});
	const selectedDay = $derived(selected ? dayKey(selected.y, selected.m, selected.d) : '');
	const minDay = $derived(min?.slice(0, 10));
	const maxDay = $derived(max?.slice(0, 10));
	const todayKey = dayKey(now.getFullYear(), now.getMonth(), now.getDate());

	const monthLabel = $derived(new Intl.DateTimeFormat(intlLocale(), { year: 'numeric', month: 'long' }).format(new Date(viewYear, viewMonth, 1)));
	const weekdays = $derived.by(() => {
		const format = new Intl.DateTimeFormat(intlLocale(), { weekday: 'narrow' });
		// 2023-01-01 was a Sunday; the grid starts on Sunday.
		return Array.from({ length: 7 }, (_, i) => format.format(new Date(2023, 0, 1 + i)));
	});
	const fullDate = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'full' }));
	const summary = $derived(selected
		? new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'long', timeStyle: 'short' }).format(new Date(selected.y, selected.m, selected.d, selected.h, selected.min))
		: '');
	const cells = $derived.by(() => {
		const lead = new Date(viewYear, viewMonth, 1).getDay();
		const count = new Date(viewYear, viewMonth + 1, 0).getDate();
		return [...Array<null>(lead).fill(null), ...Array.from({ length: count }, (_, i) => {
			const key = dayKey(viewYear, viewMonth, i + 1);
			return { day: i + 1, key, label: fullDate.format(new Date(viewYear, viewMonth, i + 1)),
				disabled: (!!minDay && key < minDay) || (!!maxDay && key > maxDay) };
		})];
	});
	const viewKey = $derived(`${viewYear}-${pad(viewMonth + 1)}`);
	const prevDisabled = $derived(!!minDay && viewKey <= minDay.slice(0, 7));
	const nextDisabled = $derived(!!maxDay && viewKey >= maxDay.slice(0, 7));
	const hourDisabled = (h: number) => !selected || !(
		(!min || `${selectedDay}T${pad(h)}:59` >= min) && (!max || `${selectedDay}T${pad(h)}:00` <= max));
	const minuteDisabled = (m: number) => {
		const local = selected ? `${selectedDay}T${pad(selected.h)}:${pad(m)}` : '';
		return !local || (!!min && local < min) || (!!max && local > max);
	};
	/** Roving tab stop: the selected day if visible, else the first enabled day of the month. */
	const focusDay = $derived(cells.find((cell) => cell?.key === selectedDay && !cell.disabled)?.key
		?? cells.find((cell) => cell && !cell.disabled)?.key);

	let root: HTMLDivElement | undefined = $state();

	function shiftMonth(delta: number) {
		const next = new Date(viewYear, viewMonth + delta, 1);
		viewYear = next.getFullYear();
		viewMonth = next.getMonth();
	}
	function pickDay(key: string) {
		onchange(clamp(`${key}T${selected ? `${pad(selected.h)}:${pad(selected.min)}` : '00:00'}`));
	}
	function pickHour(h: number) {
		if (selected) onchange(clamp(`${selectedDay}T${pad(h)}:${pad(selected.min)}`));
	}
	function pickMinute(m: number) {
		if (selected) onchange(`${selectedDay}T${pad(selected.h)}:${pad(m)}`);
	}

	async function focusSelector(selector: string) {
		await tick();
		root?.querySelector<HTMLButtonElement>(selector)?.focus();
	}
	function onDayKey(event: KeyboardEvent, key: string) {
		const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
		if (!step) return;
		event.preventDefault();
		const [y, m, d] = key.split('-').map(Number);
		const target = new Date(y, m - 1, d + step);
		const next = dayKey(target.getFullYear(), target.getMonth(), target.getDate());
		if ((minDay && next < minDay) || (maxDay && next > maxDay)) return;
		if (target.getMonth() !== viewMonth || target.getFullYear() !== viewYear) {
			viewYear = target.getFullYear();
			viewMonth = target.getMonth();
		}
		pickDay(next);
		void focusSelector(`[data-day="${next}"]`);
	}
	function onTimeKey(event: KeyboardEvent, unit: 'hour' | 'minute', current: number) {
		const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
		if (!step) return;
		event.preventDefault();
		const limit = unit === 'hour' ? 24 : 60;
		const size = unit === 'hour' ? 1 : minuteStep;
		const first = current % size === 0 ? current + step * size : (step > 0 ? Math.ceil(current / size) : Math.floor(current / size)) * size;
		for (let next = first; next >= 0 && next < limit; next += step * size) {
			if (unit === 'hour' ? hourDisabled(next) : minuteDisabled(next)) continue;
			if (unit === 'hour') pickHour(next);
			else pickMinute(next);
			void focusSelector(`[data-${unit}="${next}"]`);
			return;
		}
	}

	// Keep the chosen hour and minute centred in their scroll columns without scrolling the page.
	$effect(() => {
		if (!selected || !root) return;
		for (const [unit, n] of [['hour', selected.h], ['minute', selected.min]] as const) {
			const button = root.querySelector<HTMLElement>(`[data-${unit}="${n}"]`);
			const column = button?.parentElement;
			if (button && column) column.scrollTop = button.offsetTop - column.offsetTop - (column.clientHeight - button.offsetHeight) / 2;
		}
	});
</script>

<div bind:this={root} {id} class="picker" class:picker-invalid={invalid} role="group" data-value={value} aria-label={ariaLabel} aria-describedby={ariaDescribedby} aria-disabled={disabled || undefined}>
	<output class="picker-summary" aria-live="polite">{summary}</output>
	<div class="picker-body">
		<div class="picker-calendar">
			<div class="picker-month">
				<button type="button" class="picker-nav" aria-label={t('dateTimePicker.previousMonth')} disabled={disabled || prevDisabled} onclick={() => shiftMonth(-1)}>
					<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
				</button>
				<span class="picker-month-label" aria-live="polite">{monthLabel}</span>
				<button type="button" class="picker-nav" aria-label={t('dateTimePicker.nextMonth')} disabled={disabled || nextDisabled} onclick={() => shiftMonth(1)}>
					<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
				</button>
			</div>
			<div class="picker-days" role="group" aria-label={t('dateTimePicker.calendar')}>
				{#each weekdays as weekday}<span class="picker-weekday" aria-hidden="true">{weekday}</span>{/each}
				{#each cells as cell}
					{#if cell}
						<button type="button" class="picker-day" class:picker-selected={cell.key === selectedDay} class:picker-today={cell.key === todayKey}
							data-day={cell.key} aria-label={cell.label} aria-pressed={cell.key === selectedDay} aria-current={cell.key === todayKey ? 'date' : undefined}
							tabindex={cell.key === focusDay ? 0 : -1} disabled={disabled || cell.disabled}
							onclick={() => pickDay(cell.key)} onkeydown={(event) => onDayKey(event, cell.key)}>{cell.day}</button>
					{:else}<span aria-hidden="true"></span>{/if}
				{/each}
			</div>
		</div>
		<div class="picker-time">
			{#each [['hour', HOURS, selected?.h], ['minute', MINUTES, selected?.min]] as const as [unit, list, current]}
				<div class="picker-column" role="group" aria-label={t(unit === 'hour' ? 'dateTimePicker.hour' : 'dateTimePicker.minute')}>
					{#each list as n}
						{@const off = unit === 'hour' ? hourDisabled(n) : minuteDisabled(n)}
						<button type="button" class="picker-cell" class:picker-selected={n === current} data-hour={unit === 'hour' ? n : undefined} data-minute={unit === 'minute' ? n : undefined}
							aria-pressed={n === current} tabindex={n === (list.includes(current ?? -1) ? current : list[0]) ? 0 : -1} disabled={disabled || off}
							onclick={() => (unit === 'hour' ? pickHour(n) : pickMinute(n))} onkeydown={(event) => onTimeKey(event, unit, n)}>{pad(n)}</button>
					{/each}
				</div>
			{/each}
		</div>
	</div>
</div>

<style>
	.picker {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		width: fit-content;
		max-width: 100%;
		min-width: 0;
		padding: 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-lg);
		background: var(--color-surface-sunken);
	}
	.picker-invalid { border-color: var(--color-state-danger-text); }
	.picker-summary {
		font-size: var(--type-body);
		font-weight: 600;
		color: var(--color-ink-0);
		font-variant-numeric: tabular-nums;
	}
	.picker-body { display: flex; align-items: flex-start; gap: 0.75rem; }
	.picker-calendar { flex: none; width: 17rem; min-width: 0; }
	.picker-month { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; margin-bottom: 0.25rem; }
	.picker-month-label { font-size: var(--type-body); font-weight: 500; color: var(--color-ink-1); }
	.picker-days { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 0.125rem; }
	.picker-weekday { text-align: center; font-size: var(--type-support); color: var(--color-ink-2); padding: 0.25rem 0; }
	.picker-time { display: flex; gap: 0.25rem; flex: 0 0 auto; }
	.picker-column {
		display: flex;
		flex-direction: column;
		gap: 0.125rem;
		width: 3.25rem;
		max-height: 16.5rem;
		overflow-y: auto;
		overscroll-behavior: contain;
		scrollbar-width: thin;
		border-left: 1px solid var(--color-line-1);
		padding-left: 0.25rem;
	}
	.picker-nav,
	.picker-day,
	.picker-cell {
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--color-ink-1);
		font-size: var(--type-body);
		font-variant-numeric: tabular-nums;
		cursor: pointer;
		transition: background var(--motion-duration-fast) var(--motion-ease-standard), color var(--motion-duration-fast) var(--motion-ease-standard);
	}
	.picker-nav { display: inline-grid; place-items: center; width: 2rem; height: 2rem; }
	.picker-nav svg { width: 1rem; height: 1rem; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
	.picker-day { height: 2.25rem; }
	.picker-cell { flex: 0 0 auto; min-height: 2rem; }
	.picker-today { box-shadow: inset 0 0 0 1px var(--color-line-2); }
	.picker-nav:hover:not(:disabled),
	.picker-day:hover:not(:disabled),
	.picker-cell:hover:not(:disabled) { background: var(--color-surface-selected); color: var(--color-ink-0); }
	.picker-selected,
	.picker-selected:hover:not(:disabled) {
		background: var(--accent-soft);
		box-shadow: inset 0 0 0 1px var(--color-accent);
		color: var(--color-ink-0);
		font-weight: 600;
	}
	.picker-nav:focus-visible,
	.picker-day:focus-visible,
	.picker-cell:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.picker-nav:disabled,
	.picker-day:disabled,
	.picker-cell:disabled { opacity: 0.35; cursor: not-allowed; }
	@media (max-width: 767px), (pointer: coarse) {
		.picker-day,
		.picker-cell { min-height: 2.5rem; }
	}
	/* Phones: the time columns move under a full-width calendar instead of squeezing it. */
	@media (max-width: 479px) {
		.picker { width: auto; }
		.picker-body { flex-wrap: wrap; }
		.picker-calendar { width: 100%; }
		.picker-column { max-height: 10rem; }
	}
</style>
