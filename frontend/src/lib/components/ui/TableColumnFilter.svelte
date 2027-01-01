<script lang="ts" generics="Row">
	import { untrack } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { TABLE_MISSING_VALUE, type TableColumn, type TableOption, type TableView } from '$lib/utils/tableView.svelte';
	import { compileRegexSearch, matchesRegexSearch } from '$lib/utils/regexSearch';
	import Button from './Button.svelte';
	import Field from './Field.svelte';
	import SelectionCheckbox from './SelectionCheckbox.svelte';
	import TextInput from './TextInput.svelte';

	/**
	 * The filter of one column, shared by the header popover and the mobile sheet. No checked value means
	 * no filter; every click changes the rows at once. Only the value list scrolls.
	 */
	let { view, column, list = $bindable(null), layout = 'popover', selectAll = false }: {
		view: TableView<Row>;
		column: TableColumn<Row>;
		/** The scrolling value list, which the popover measures to choose its place. */
		list?: HTMLDivElement | null;
		layout?: 'popover' | 'sheet';
		selectAll?: boolean;
	} = $props();

	/** Rows are added while scrolling, so a column with thousands of names opens as fast as one with ten. */
	const CHUNK = 200;
	const uid = $props.id();
	const chosen = $derived(view.selected(column.key));
	const rangeActive = $derived(Boolean(column.rangeFilter && (column.rangeFilter.min() || column.rangeFilter.max())));
	const options = $derived(view.options(column.key));
	let query = $state('');
	let limit = $state(CHUNK);
	let freeValue = $state('');
	let rangeMin = $state('');
	let rangeMax = $state('');
	const compiled = $derived(compileRegexSearch(query));
	// Values chosen before opening come first. The order then stays put, so no row moves under the pointer.
	const pinned = new Set(untrack(() => view.selected(column.key)));
	const matches = $derived.by(() => {
		const found = options.filter((option) => matchesRegexSearch(compiled, [optionLabel(option), ...option.searchText ?? []]));
		return pinned.size ? [...found.filter((option) => pinned.has(option.value)), ...found.filter((option) => !pinned.has(option.value))] : found;
	});

	$effect(() => {
		void view.selected(column.key);
		void column.rangeFilter?.min();
		void column.rangeFilter?.max();
		untrack(syncDrafts);
	});

	function syncDrafts() {
		freeValue = chosen[0] === TABLE_MISSING_VALUE ? '' : chosen[0] ?? '';
		rangeMin = column.rangeFilter?.min() ?? '';
		rangeMax = column.rangeFilter?.max() ?? '';
	}

	function optionLabel(option: TableOption): string {
		return option.value === TABLE_MISSING_VALUE ? t('table.missing') : option.label || t('table.emptyValue');
	}

	function toggle(value: string) {
		if (chosen.includes(value)) view.setFilter(column.key, chosen.filter((item) => item !== value));
		else view.setFilter(column.key, column.filterMode === 'single' ? [value] : [...chosen, value]);
	}

	function chooseMatches() {
		view.setFilter(column.key, [...chosen, ...matches.map((option) => option.value)]);
	}

	function applyRange(min: string, max: string) {
		const range = column.rangeFilter;
		if (range && (min !== range.min() || max !== range.max())) range.onchange(min, max);
	}

	function reset() {
		view.clearFilter(column.key);
		applyRange('', '');
		syncDrafts();
	}

	function onscroll(event: Event) {
		const element = event.currentTarget as HTMLElement;
		if (limit < matches.length && element.scrollHeight - element.scrollTop - element.clientHeight < 400) limit += CHUNK;
	}

	const applyOnEnter = (apply: () => void) => (event: KeyboardEvent) => {
		if (event.key !== 'Enter') return;
		event.preventDefault();
		apply();
	};
</script>

<div class="column-filter-body" class:sheet={layout === 'sheet'}>
	{#if column.onFilterChange || column.rangeFilter}<p class="note">{t('table.nativeFilterScope')}</p>{/if}
	{#if column.filterFreeValue}
		<div class="free-value">
			<Field label={t('table.filterValue')} for={`${uid}-free`}>
				<TextInput id={`${uid}-free`} bind:value={freeValue} onkeydown={applyOnEnter(() => view.setFilter(column.key, freeValue ? [freeValue] : []))} />
			</Field>
			<Button variant="secondary" size="xs" onclick={() => view.setFilter(column.key, freeValue ? [freeValue] : [])}>{t('table.apply')}</Button>
		</div>
	{/if}
	{#if column.rangeFilter}
		<div class="range">
			<Field label={t('table.minimum')} for={`${uid}-minimum`}><TextInput id={`${uid}-minimum`} inputmode="numeric" bind:value={rangeMin} onkeydown={applyOnEnter(() => applyRange(rangeMin, rangeMax))} /></Field>
			<Field label={t('table.maximum')} for={`${uid}-maximum`}><TextInput id={`${uid}-maximum`} inputmode="numeric" bind:value={rangeMax} onkeydown={applyOnEnter(() => applyRange(rangeMin, rangeMax))} /></Field>
			<Button variant="secondary" size="xs" onclick={() => applyRange(rangeMin, rangeMax)}>{t('table.apply')}</Button>
		</div>
	{/if}
	{#if options.length}
		<div class="value-search">
			<TextInput id={`${uid}-search`} type="search" bind:value={query} oninput={() => { limit = CHUNK; }} ariaLabel={t('table.searchValues')} placeholder={t('table.regexPlaceholder')} ariaInvalid={compiled.error} />
			{#if compiled.error}<p id={`${uid}-search-message`} class="search-error" role="alert">{t('table.regexError')}</p>{/if}
		</div>
	{/if}
	<div class="filter-actions">
		<span class="chosen-count" aria-live="polite">{chosen.length ? t('selection.count', { count: chosen.length }) : t('table.showingAll')}</span>
		{#if selectAll && !query && column.filterMode !== 'single'}
			<Button variant="ghost" size="xs" disabled={options.every((option) => chosen.includes(option.value))} onclick={() => view.setFilter(column.key, options.map((option) => option.value))}>{t('table.selectAll')}</Button>
		{/if}
		{#if query && !compiled.error && matches.length && column.filterMode !== 'single'}
			<Button variant="ghost" size="xs" onclick={chooseMatches}>{t('table.selectMatches', { count: matches.length.toLocaleString(intlLocale()) })}</Button>
		{/if}
		<Button variant="ghost" size="xs" disabled={!chosen.length && !rangeActive} onclick={reset}>{t('table.resetFilter')}</Button>
	</div>
	{#if options.length}
		<div bind:this={list} class="filter-values" role="group" aria-label={t('table.filterColumn', { column: column.label })} {onscroll}>
			{#each matches.slice(0, limit) as option, index (option.value)}
				<div class="filter-value">
					<SelectionCheckbox id={`${uid}-value-${index}`} checked={chosen.includes(option.value)} ariaLabel={optionLabel(option)} onclick={() => toggle(option.value)} />
					<label for={`${uid}-value-${index}`} class="value-label"><span>{optionLabel(option)}</span>{#if option.count !== null}<span class="value-count">{option.count.toLocaleString(intlLocale())}</span>{/if}</label>
				</div>
			{:else}<p class="note">{t('search.noMatch')}</p>{/each}
		</div>
	{/if}
</div>

<style>
	.column-filter-body { display: flex; flex-direction: column; min-height: 0; flex: 1 1 auto; }
	.note { margin: 0; padding: 0.375rem 0.75rem; color: var(--color-ink-2); font-size: var(--type-support); line-height: 1.4; }
	.free-value, .range { display: flex; align-items: flex-end; gap: 0.5rem; padding: 0.375rem 0.75rem; }
	.free-value :global(.field), .range :global(.field) { flex: 1; min-width: 0; }
	.value-search { padding: 0.375rem 0.75rem; }
	.search-error { margin: 0.25rem 0 0; color: var(--color-state-danger-text); font-size: var(--type-support); line-height: 1.4; }
	.filter-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0 0.25rem; min-height: 2rem; padding: 0 0.25rem 0.25rem 0.75rem; }
	.chosen-count { flex: 1; color: var(--color-ink-2); font-size: var(--type-support); font-variant-numeric: tabular-nums; }
	/* The rest stays in place; only the values scroll. */
	.filter-values { flex: 1 1 auto; min-height: 5rem; overflow-y: auto; overscroll-behavior: contain; border-top: 1px solid var(--color-line); }
	.filter-value { display: flex; align-items: center; gap: 0.5rem; min-height: 2rem; padding: 0.125rem 0.75rem; }
	.filter-value:hover { background: var(--color-surface-selected); }
	.value-label { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; align-self: stretch; flex: 1; min-width: 0; overflow-wrap: anywhere; cursor: pointer; }
	.value-count { font-variant-numeric: tabular-nums; color: var(--color-ink-2); }
	.sheet .filter-values { max-height: max(28rem, 60dvh); }
	@media (max-width: 767px), (pointer: coarse) { .filter-value { min-height: var(--control-touch-height); } }
</style>
