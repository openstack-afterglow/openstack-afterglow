<script lang="ts">
	import LoadingState, { type LoadingVariant } from './LoadingState.svelte';
	import TablePlaceholderRow from './TablePlaceholderRow.svelte';

	/** First-load placeholder inside `<tbody>`: header stays on top, loading sits right under it. */
	let { colspan, label, variant = 'surface' }: { colspan: number; label?: string; variant?: LoadingVariant } = $props();
</script>

<TablePlaceholderRow {colspan}>
	<LoadingState {variant} {label} columns={variant === 'table' ? colspan : undefined} />
</TablePlaceholderRow>
