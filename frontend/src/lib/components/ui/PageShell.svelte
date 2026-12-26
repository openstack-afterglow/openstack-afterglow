<script lang="ts">
	import type { Snippet } from 'svelte';
	interface Props {
		class?: string;
		wide?: boolean;
		children: Snippet;
	}

	let { class: className = '', wide = false, children }: Props = $props();
</script>

<div class="page-shell p-4 md:p-6 {className}" class:wide>
	{@render children()}
</div>

<style>
	.page-shell {
		box-sizing: border-box;
		min-width: 0;
		width: 100%;
		max-width: var(--app-content-max-width);
		margin-inline: auto;
	}
	.page-shell.wide { max-width: none; }
	.page-shell:has(> :global(.loading-state--surface)) {
		display: flex;
		flex-direction: column;
		min-height: calc(100dvh - var(--app-header-height));
	}
	.page-shell > :global(.loading-state--surface) { height: auto; }
</style>
