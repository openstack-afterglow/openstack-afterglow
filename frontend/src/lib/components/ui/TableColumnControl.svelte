<script lang="ts" generics="Row">
	import { getContext, tick } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { TABLE_VIEW_VISIBILITY, type TableView } from '$lib/utils/tableView.svelte';
	import Button from './Button.svelte';
	import TableColumnFilter from './TableColumnFilter.svelte';
	import { dialogFocus } from '$lib/utils/dialogFocus';

	let { view, columnKey, class: className = '' }: { view: TableView<Row>; columnKey: string; class?: string } = $props();
	const uid = $props.id();
	const ownerVisible = getContext<(() => boolean) | undefined>(TABLE_VIEW_VISIBILITY);
	const column = $derived(view.columns.find((item) => item.key === columnKey));
	const sortOrders = ['ascending', 'descending', 'none'] as const;
	const direction = $derived(view.direction(columnKey));
	const rangeActive = $derived(Boolean(column?.rangeFilter && (column.rangeFilter.min() || column.rangeFilter.max())));
	const activeCount = $derived(view.selected(columnKey).length + (rangeActive ? 1 : 0));
	let open = $state(false);
	let modalHost = $state(false);
	let trigger = $state<HTMLButtonElement | null>(null);
	let popover = $state<HTMLDivElement | null>(null);
	let style = $state('');
	let list = $state<HTMLDivElement | null>(null);
	/** Heights taken when the menu opens: with ten values, and with all values. */
	let sizes = { minimum: 0, natural: 0 };
	const VISIBLE_VALUES = 10;

	function portal(node: HTMLElement) {
		document.body.appendChild(node);
		return { destroy: () => node.remove() };
	}

	function position(event?: Event) {
		if (!trigger || !popover) return;
		const rect = trigger.getBoundingClientRect();
		const padding = 12;
		const gap = 4;
		const viewport = window.visualViewport;
		const viewportTop = viewport?.offsetTop ?? 0;
		const viewportLeft = viewport?.offsetLeft ?? 0;
		const viewportHeight = viewport?.height ?? window.innerHeight;
		const viewportWidth = viewport?.width ?? window.innerWidth;
		const ownsFocus = popover.contains(document.activeElement);
		if (event?.type === 'scroll' && event.target !== viewport && !ownsFocus
			&& rect.height > 0 && (rect.bottom <= 0 || rect.top >= window.innerHeight)) {
			closeMenu();
			return;
		}
		// Keep editing reachable when a soft keyboard shrinks or pans the visual viewport.
		const top = viewportTop + padding;
		const bottom = viewportTop + viewportHeight - padding;
		const right = viewportLeft + viewportWidth - padding;
		const anchorTop = Math.max(top, Math.min(rect.top, bottom));
		const anchorBottom = Math.max(top, Math.min(rect.bottom, bottom));
		const below = Math.max(0, bottom - anchorBottom - gap);
		const above = Math.max(0, anchorTop - top - gap);
		const width = Math.max(0, Math.min(352, viewportWidth - padding * 2));
		let left = Math.min(Math.max(viewportLeft + padding, rect.left), right - width);
		let vertical: string;
		let height: number;
		if (below >= sizes.minimum) {
			vertical = `top:${anchorBottom + gap}px;`;
			height = below;
		} else if (above >= sizes.minimum) {
			vertical = `bottom:${window.innerHeight - anchorTop + gap}px;`;
			height = above;
		} else {
			// Neither side shows ten values: use the whole height, beside the heading when there is room.
			height = bottom - top;
			const used = Math.min(height, sizes.natural);
			vertical = `top:${Math.max(top, Math.min(anchorBottom + gap, bottom - used))}px;`;
			if (rect.right + gap + width <= right) left = rect.right + gap;
			else if (rect.left - gap - width >= viewportLeft + padding) left = rect.left - gap - width;
		}
		style = `left:${left}px;${vertical}width:${width}px;max-height:${height}px;`;
	}

	function measure() {
		if (!popover) return;
		const values = list ? [...list.children].slice(0, VISIBLE_VALUES) : [];
		const chrome = popover.offsetHeight - (list?.offsetHeight ?? 0);
		sizes = {
			minimum: chrome + values.reduce((total, value) => total + (value as HTMLElement).offsetHeight, 1),
			natural: chrome + (list?.scrollHeight ?? 0),
		};
	}

	async function openMenu() {
		style = 'width:min(22rem, calc(100vw - 1.5rem));';
		modalHost = Boolean(trigger?.closest('[aria-modal="true"]'));
		trigger?.focus();
		open = true;
		await tick();
		if (!open) return;
		measure();
		position();
		// On touch the search would open the keyboard over the values, so the menu itself takes focus.
		if (window.matchMedia?.('(pointer: coarse)').matches) popover?.focus();
		else popover?.querySelector<HTMLInputElement>('input')?.focus();
	}

	function closeMenu(restore = false) {
		open = false;
		if (restore) trigger?.focus();
	}

	function chooseSort(next: 'ascending' | 'descending' | 'none') {
		view.setSort(next === 'none' ? null : { key: columnKey, direction: next === 'ascending' ? 'asc' : 'desc' });
	}

	function handleKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') {
			event.preventDefault();
			event.stopPropagation();
			closeMenu(true);
			return;
		}
		const focusable = [...(popover?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled)') ?? [])];
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			const current = focusable.indexOf(document.activeElement as HTMLElement);
			const next = current + (event.key === 'ArrowDown' ? 1 : -1);
			if (focusable.length) {
				event.preventDefault();
				focusable[(next + focusable.length) % focusable.length]?.focus();
			}
		}
		if (event.key === 'Tab' && ((event.shiftKey && document.activeElement === focusable[0]) || (!event.shiftKey && document.activeElement === focusable.at(-1)))) {
			closeMenu(true);
			if (event.shiftKey) event.preventDefault();
		}
	}
	$effect(() => {
		if (open && ownerVisible && !ownerVisible()) closeMenu();
	});


	$effect(() => {
		if (!open) return;
		const outside = (event: PointerEvent) => {
			const target = event.target as Node;
			if (!popover?.contains(target) && !trigger?.contains(target)) closeMenu();
		};
		const focusOutside = (event: FocusEvent) => {
			const target = event.target as Node;
			if (!popover?.contains(target) && !trigger?.contains(target)) closeMenu();
		};
		const viewport = window.visualViewport;
		document.addEventListener('pointerdown', outside);
		document.addEventListener('focusin', focusOutside);
		window.addEventListener('resize', position);
		window.addEventListener('scroll', position, true);
		viewport?.addEventListener('resize', position);
		viewport?.addEventListener('scroll', position);
		return () => {
			document.removeEventListener('pointerdown', outside);
			document.removeEventListener('focusin', focusOutside);
			window.removeEventListener('resize', position);
			window.removeEventListener('scroll', position, true);
			viewport?.removeEventListener('resize', position);
			viewport?.removeEventListener('scroll', position);
		};
	});
</script>

{#if column}
	<span class="table-column-control {className}">
		{#if column.sortable !== false}
			<Button variant="ghost" size="xs" onclick={() => view.toggleSort(columnKey)} ariaLabel={t('table.sortColumn', { column: column.label, direction: t(`table.${direction}`) })} title={t('table.sortCycle')}>
				<span class="column-label">{column.label}</span>
				<svg width="12" height="14" viewBox="0 0 12 14" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
					{#if direction !== 'descending'}<path d="M3 11V3M.5 5.5 3 3l2.5 2.5" />{/if}
					{#if direction !== 'ascending'}<path d="M9 3v8m-2.5-2.5L9 11l2.5-2.5" />{/if}
				</svg>
			</Button>
		{:else}<span class="column-label">{column.label}</span>{/if}
		{#if column.filterable !== false}
			<button bind:this={trigger} type="button" class="column-filter" class:active={activeCount > 0} aria-label={t('table.filterColumn', { column: column.label })} aria-describedby={activeCount ? `${uid}-filter-state` : undefined} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? `${uid}-popover` : undefined} title={t('table.filterColumn', { column: column.label })} onclick={() => open ? closeMenu() : void openMenu()}>
				<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h12L9.5 8v4l-3 1V8L2 3Z" /></svg>
				{#if activeCount}<span class="filter-count">{activeCount.toLocaleString(intlLocale())}</span>{/if}
			</button>
			{#if activeCount}<span hidden id={`${uid}-filter-state`}>{t('selection.count', { count: activeCount })}</span>{/if}
		{/if}
	</span>
	{#if open}
		<div use:portal use:dialogFocus={{ enabled: modalHost, onEscape: () => closeMenu(true), initialFocus: 'input' }} bind:this={popover} id={`${uid}-popover`} role="dialog" aria-label={t('table.filterColumn', { column: column.label })} tabindex="-1" class="table-column-popover" {style} onkeydown={handleKeydown}>
			<div class="popover-heading"><strong>{column.label}</strong><Button variant="ghost" size="xs" ariaLabel={t('actions.close')} onclick={() => closeMenu(true)}><svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m4 4 8 8m0-8-8 8" /></svg></Button></div>
			{#if column.sortable !== false}
				<div class="sort-options" role="group" aria-label={t('table.sortOrder')}>
					{#each sortOrders as order}
						<Button variant="ghost" size="xs" ariaPressed={direction === order} onclick={() => chooseSort(order)}>{t(`table.${order}`)}</Button>
					{/each}
				</div>
			{/if}
			<TableColumnFilter {view} {column} bind:list />
		</div>
	{/if}
{/if}

<style>
	.table-column-control { display: inline-flex; align-items: center; gap: 0.125rem; min-width: 0; max-width: 100%; }
	.column-label { min-width: min-content; white-space: normal; word-break: keep-all; overflow-wrap: normal; }
	.column-filter { display: inline-flex; align-items: center; justify-content: center; gap: 0.125rem; flex: 0 0 auto; min-width: var(--control-height); min-height: var(--control-height); padding: 0.25rem; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--color-ink-2); cursor: pointer; }
	.column-filter:hover, .column-filter.active { background: var(--color-surface-selected); color: var(--color-ink-0); }
	.column-filter:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.filter-count { font-size: var(--type-support); font-variant-numeric: tabular-nums; }
	.table-column-popover { position: fixed; z-index: var(--z-popover); display: flex; flex-direction: column; overflow: auto; border: 1px solid var(--color-line-2); border-radius: var(--radius-lg); background: var(--color-surface-raised); box-shadow: var(--shadow-popover); color: var(--color-ink-1); font-size: var(--type-body); font-weight: 400; text-align: start; }
	.popover-heading { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; padding: 0.25rem 0.75rem; }
	.popover-heading strong { min-width: 0; overflow-wrap: anywhere; }
	.sort-options { display: flex; flex-wrap: wrap; gap: 0.25rem; padding: 0.125rem 0.5rem; border-block: 1px solid var(--color-line); }
	.popover-heading, .sort-options { flex: 0 0 auto; }
	@media (max-width: 767px), (pointer: coarse) { .column-filter { min-width: var(--control-touch-height); min-height: var(--control-touch-height); } }
	@media (forced-colors: active) { .column-filter:focus-visible { outline: 2px solid CanvasText; } .column-filter.active { border-color: Highlight; } }
</style>
