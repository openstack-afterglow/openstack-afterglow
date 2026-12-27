<script lang="ts" generics="Row">
	import type { TableView } from '$lib/utils/tableView.svelte';
	import RegexSearch from './RegexSearch.svelte';
	import TableFilterSheet from './TableFilterSheet.svelte';
	import TableViewControls from './TableViewControls.svelte';

	/**
	 * The single search and filter control of a table. Place it directly above the list.
	 * `compact` (sections inside a detail view) keeps search inside the filter sheet instead of a separate box.
	 * Nothing renders while the list has no rows, unless a condition is active and must stay removable.
	 */
	interface Props {
		view: TableView<Row>;
		/** Id of the search input. Omit for a list that has filters but no text search. */
		id?: string;
		search?: string;
		label?: string;
		placeholder?: string;
		compact?: boolean;
		/** For pickers whose candidates load later: keep the search box so a query can be typed first. */
		persistent?: boolean;
		/** Pass `lg:hidden` when desktop column headers already carry sort and filter. */
		class?: string;
	}
	let { view, id, search = $bindable(''), label, placeholder, compact = false, persistent = false, class: className = '' }: Props = $props();
	const active = $derived(Boolean(search || view.sort || Object.keys(view.filters).length
		|| view.columns.some((column) => column.rangeFilter && (column.rangeFilter.min() || column.rangeFilter.max()))));
</script>

{#if persistent || view.total > 0 || active}
	<div class="table-controls" class:compact>
		{#if compact}
			<TableFilterSheet {view} searchId={id} bind:search />
		{:else}
			{#if id}<RegexSearch {id} bind:value={search} {label} {placeholder} class="table-controls-search" />{/if}
			<TableViewControls {view} class={className} />
		{/if}
	</div>
{/if}

<style>
	.table-controls { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.5rem 0.75rem; width: 100%; min-width: 0; margin-bottom: 0.75rem; }
	.table-controls.compact { justify-content: flex-end; margin-bottom: 0.5rem; }
	.table-controls :global(.table-controls-search) { flex: 1 1 12rem; min-width: 0; }
	/* One row: the placeholder names the box on screen. Label and regex help stay for assistive technology;
	   an invalid pattern still shows its error. */
	.table-controls :global(.table-controls-search .field-label),
	.table-controls :global(.table-controls-search .field-help) {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
	.table-controls :global(.table-controls-search) { position: relative; }
</style>
