<script lang="ts" generics="Row">
	import type { TableView } from '$lib/utils/tableView.svelte';
	import TableFilterSheet from './TableFilterSheet.svelte';
	import TableViewControls from './TableViewControls.svelte';

	/**
	 * The sort and filter control of a table, placed directly above the list. It has no search box:
	 * the filter of each column searches that column's values.
	 * `compact` (sections inside a detail view) puts everything behind one filter button.
	 * Nothing renders while the list has no rows, unless a condition is active and must stay removable.
	 */
	interface Props {
		view: TableView<Row>;
		compact?: boolean;
		/** For lists whose conditions choose what is loaded: keep the control while there are no rows. */
		persistent?: boolean;
		/** Pass `lg:hidden` when desktop column headers already carry sort and filter. */
		class?: string;
	}
	let { view, compact = false, persistent = false, class: className = '' }: Props = $props();
	const active = $derived(Boolean(view.sort || Object.keys(view.filters).length
		|| view.columns.some((column) => column.rangeFilter && (column.rangeFilter.min() || column.rangeFilter.max()))));
</script>

{#if persistent || view.total > 0 || active}
	<div class="table-controls" class:compact>
		{#if compact}
			<TableFilterSheet {view} />
		{:else}
			<TableViewControls {view} class={className} />
		{/if}
	</div>
{/if}

<style>
	.table-controls { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.5rem 0.75rem; width: 100%; min-width: 0; margin-bottom: 0.75rem; }
	.table-controls.compact { justify-content: flex-end; margin-bottom: 0.5rem; }
	/* The headings of the table carry the controls on desktop, so no empty line stays above it. */
	.table-controls:not(:has(*)) { display: none; }
</style>
