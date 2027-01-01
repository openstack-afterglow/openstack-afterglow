<script lang="ts" generics="Row">
	import { getContext } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { TABLE_VIEW_VISIBILITY, type TableColumn, type TableSort, type TableView } from '$lib/utils/tableView.svelte';
	import Button from './Button.svelte';
	import Field from './Field.svelte';
	import RegexSearch from './RegexSearch.svelte';
	import SelectInput from './SelectInput.svelte';
	import SlideOver from './SlideOver.svelte';
	import TableColumnFilter from './TableColumnFilter.svelte';

	/**
	 * Mobile card-mode replacement for the per-column control row: one trigger opens a full-width
	 * sheet. Local choices change rows immediately; provider queries are applied together.
	 */
	let { view, searchId, search = $bindable(''), label, placeholder, iconTrigger = false, selectAll = false }: {
		view: TableView<Row>; searchId?: string; search?: string; label?: string; placeholder?: string;
		/** A settings icon without text, for toolbars that already carry a search box. */
		iconTrigger?: boolean;
		/** Offer choosing every value of a column at once. */
		selectAll?: boolean;
	} = $props();

	const uid = $props.id();
	const ownerVisible = getContext<(() => boolean) | undefined>(TABLE_VIEW_VISIBILITY);
	let open = $state(false);
	let expanded = $state<string | null>(null);
	let draftSearch = $state('');
	let draftSort = $state<TableSort | null>(null);
	let draftFilters = $state<Record<string, string[]>>({});
	const nativeQuery = $derived(view.columns.some((column) => column.onFilterChange));
	const currentSort = $derived(open && nativeQuery ? draftSort : view.sort);

	function changeSort(sort: TableSort | null) {
		if (nativeQuery) draftSort = sort;
		else view.setSort(sort);
	}

	function chosen(key: string): string[] {
		return (open ? draftFilters[key] : undefined) ?? view.selected(key);
	}

	const sheetView = new Proxy<TableView<Row>>({} as TableView<Row>, {
		get(_target, key) {
			if (key === 'selected') return chosen;
			if (key === 'setFilter' || key === 'clearFilter') return (columnKey: string, values: string[] = []) => {
				if (view.columns.some((column) => column.key === columnKey && column.onFilterChange)) {
					draftFilters = { ...draftFilters, [columnKey]: values };
				} else view.setFilter(columnKey, values);
			};
			return Reflect.get(view, key);
		},
	});

	function applyQuery() {
		if (searchId) search = draftSearch;
		for (const [key, values] of Object.entries(draftFilters)) view.setFilter(key, values);
		view.setSort(draftSort);
		closeSheet();
	}

	function resetSheet() {
		if (searchId) { if (nativeQuery) draftSearch = ''; else search = ''; }
		if (!nativeQuery) return view.reset();
		draftSort = null;
		for (const column of filterColumns) sheetView.clearFilter(column.key);
	}

	const sortColumns = $derived(view.columns.filter((column) => column.sortable !== false));
	const filterColumns = $derived(view.columns.filter((column) => column.filterable !== false));
	const activeCount = $derived(filterColumns.filter((column) => conditionCount(column) > 0).length + (searchId && (open && nativeQuery ? draftSearch : search) ? 1 : 0));
	const triggerLabel = $derived(activeCount ? t('table.filtersActive', { count: activeCount.toLocaleString(intlLocale()) }) : t('table.filters'));

	function conditionCount(column: TableColumn<Row>): number {
		const range = column.rangeFilter;
		return chosen(column.key).length + (range && (range.min() || range.max()) ? 1 : 0);
	}

	function openSheet() {
		draftSearch = search;
		draftSort = view.sort;
		draftFilters = {};
		expanded = (filterColumns.find((column) => conditionCount(column) > 0) ?? (filterColumns.length === 1 ? filterColumns[0] : undefined))?.key ?? null;
		open = true;
	}

	function closeSheet() {
		open = false;
	}

	function portal(node: HTMLElement) {
		document.body.appendChild(node);
		return { destroy: () => node.remove() };
	}

	$effect(() => {
		if (open && ownerVisible && !ownerVisible()) closeSheet();
	});
</script>

<Button variant="secondary" size={iconTrigger ? 'icon' : 'sm'} ariaLabel={triggerLabel} title={triggerLabel} ariaExpanded={open} class="table-filter-trigger" onclick={openSheet}>
	{#if iconTrigger}
		<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" /></svg>
	{:else}
		<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h12L9.5 8v4l-3 1V8L2 3Z" /></svg>
		<span>{t('table.filters')}</span>
	{/if}
	{#if activeCount}<span class="filter-badge" aria-hidden="true">{activeCount.toLocaleString(intlLocale())}</span>{/if}
</Button>

{#if open}
	<div use:portal class="table-filter-sheet-host">
		<SlideOver open={true} title={t('table.filtersTitle')} onClose={closeSheet}>
			{#if searchId}
				{#if nativeQuery}<RegexSearch id={searchId} bind:value={draftSearch} {label} {placeholder} />
				{:else}<RegexSearch id={searchId} bind:value={search} {label} {placeholder} />{/if}
			{/if}
			{#if sortColumns.length}
				<section class="sheet-section" aria-labelledby={`${uid}-sort-heading`}>
					<h3 id={`${uid}-sort-heading`} class="sheet-heading">{t('table.sortOrder')}</h3>
					<Field label={t('table.sortBy')} for={`${uid}-sort-key`}>
						<SelectInput id={`${uid}-sort-key`} value={currentSort?.key ?? ''} onchange={(event) => { const key = (event.currentTarget as HTMLSelectElement).value; changeSort(key ? { key, direction: currentSort?.direction ?? 'asc' } : null); }}>
							<option value="">{t('table.none')}</option>
							{#each sortColumns as column (column.key)}<option value={column.key}>{column.label}</option>{/each}
						</SelectInput>
					</Field>
					{#if currentSort}
						{@const sort = currentSort}
						<div class="sort-direction" role="group" aria-label={t('table.sortOrder')}>
							<Button variant="ghost" size="sm" ariaPressed={sort.direction === 'asc'} onclick={() => changeSort({ key: sort.key, direction: 'asc' })}>{t('table.ascending')}</Button>
							<Button variant="ghost" size="sm" ariaPressed={sort.direction === 'desc'} onclick={() => changeSort({ key: sort.key, direction: 'desc' })}>{t('table.descending')}</Button>
						</div>
					{/if}
				</section>
			{/if}
			<!-- One open column at a time keeps its value list long. -->
			{#each filterColumns as column (column.key)}
				{@const count = conditionCount(column)}
				<section class="filter-section">
					<h3 class="filter-section-heading">
						<button type="button" aria-expanded={expanded === column.key} onclick={() => { expanded = expanded === column.key ? null : column.key; }}>
							<span class="filter-section-label">{t('table.filterColumn', { column: column.label })}</span>
							{#if count}<span class="filter-badge">{count.toLocaleString(intlLocale())}</span>{/if}
							<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
						</button>
					</h3>
					{#if expanded === column.key}<TableColumnFilter view={sheetView} {column} layout="sheet" {selectAll} />{/if}
				</section>
			{/each}
			{#snippet footer()}
				<Button variant="ghost" size="md" disabled={!activeCount && !currentSort} onclick={resetSheet}>{t('table.resetView')}</Button>
				{#if nativeQuery}<Button variant="primary" size="md" onclick={applyQuery}>{t('table.applyQuery')}</Button>
				{:else}<Button variant="primary" size="md" onclick={closeSheet}>{t('table.showRows', { count: view.rows.length.toLocaleString(intlLocale()) })}</Button>{/if}
			{/snippet}
		</SlideOver>
	</div>
{/if}

<style>
	.filter-badge { display: inline-flex; align-items: center; justify-content: center; min-width: 1.25rem; padding: 0 0.375rem; border-radius: 9999px; background: var(--color-surface-selected); color: var(--color-ink-0); font-size: var(--type-support); font-variant-numeric: tabular-nums; line-height: 1.25rem; }
	.sheet-section { display: flex; flex-direction: column; gap: 0.5rem; }
	.sheet-heading { margin: 0; font-size: var(--type-body); font-weight: 600; color: var(--color-ink-0); }
	.sort-direction { display: flex; flex-wrap: wrap; gap: 0.25rem; }
	.filter-section { border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-raised); overflow: hidden; }
	.filter-section-heading { margin: 0; font-size: var(--type-body); }
	.filter-section-heading button { display: flex; align-items: center; gap: 0.5rem; width: 100%; min-height: var(--control-touch-height); padding: 0.5rem 0.75rem; border: 0; background: transparent; cursor: pointer; color: var(--color-ink-1); font: inherit; font-weight: 500; text-align: start; }
	.filter-section-heading button:focus-visible { outline: none; box-shadow: inset 0 0 0 2px var(--color-ink-0); border-radius: var(--radius-lg); }
	.filter-section-heading button[aria-expanded='true'] svg { transform: rotate(180deg); }
	.filter-section-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
	@media (forced-colors: active) { .filter-section-heading button:focus-visible { outline: 2px solid CanvasText; } }
</style>
