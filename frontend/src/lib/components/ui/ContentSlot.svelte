<script lang="ts">
	import type { Snippet } from 'svelte';
	import LoadingState from './LoadingState.svelte';

	let { loading = false, busy = loading, label, minBlockSize, children }: {
		/** First load only. Use busy for background refresh with settled content. */
		loading?: boolean;
		busy?: boolean;
		label?: string;
		minBlockSize?: string;
		children?: Snippet;
	} = $props();
</script>

<div class="content-slot" style:min-block-size={minBlockSize} aria-busy={busy}>
	{#if loading}
		<LoadingState variant="section" {label} />
	{:else if children}
		{@render children()}
	{/if}
</div>
