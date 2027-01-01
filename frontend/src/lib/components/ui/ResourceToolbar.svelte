<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		label: string;
		filters?: Snippet;
		actions?: Snippet;
		children?: Snippet;
		class?: string;
		controlsHidden?: boolean;
	}

	let { label, filters, actions, children, controlsHidden = false, class: className = '' }: Props = $props();
</script>

<section class="resource-toolbar {className}" aria-label={label}>
	{#if children || filters}
		<div class="resource-toolbar-controls" hidden={controlsHidden}>
			{#if children}
				<div class="resource-toolbar-content">{@render children()}</div>
			{/if}
			{#if filters}
				<div class="resource-toolbar-filters">{@render filters()}</div>
			{/if}
		</div>
	{/if}
	{#if actions}
		<div class="resource-toolbar-actions">{@render actions()}</div>
	{/if}
</section>

<style>
	/* One row wherever it fits: filters take the free width, actions keep their own. */
	.resource-toolbar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem 0.75rem;
		width: 100%;
		min-width: 0;
		max-width: 100%;
		padding: 0.5rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
	}
	.resource-toolbar-controls,
	.resource-toolbar-content,
	.resource-toolbar-filters,
	.resource-toolbar-actions {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: 0.5rem;
		min-width: 0;
		max-width: 100%;
	}
	/* A control keeps its text on one line; the row wraps whole controls instead. */
	.resource-toolbar :global(:is(button, summary)) { white-space: nowrap; }
	.resource-toolbar-controls { flex: 1 1 14rem; }
	.resource-toolbar-content,
	.resource-toolbar-filters { flex: 1 1 12rem; }
	.resource-toolbar-actions { flex: 0 1 auto; margin-left: auto; }
	.resource-toolbar-controls[hidden] { display: none; }
	.resource-toolbar :global(.table-controls) { width: auto; flex: 1 1 14rem; margin-bottom: 0; }
	.resource-toolbar :global(.table-view-controls) { margin-block: 0; }
	/* On a phone the lone filter button takes its own width, so the next control shares its row. */
	@media (max-width: 767px) {
		.resource-toolbar :global(.table-controls:not(:has(.table-controls-search))) { flex: 0 1 auto; }
	}
	/* Labelled filters stay one control high: the label sits beside its control, help and errors wrap below. */
	@media (min-width: 768px) {
		.resource-toolbar :global(.field:not(.table-controls-search)) {
			flex-direction: row;
			flex-wrap: wrap;
			align-items: center;
			column-gap: 0.5rem;
		}
	}
</style>
