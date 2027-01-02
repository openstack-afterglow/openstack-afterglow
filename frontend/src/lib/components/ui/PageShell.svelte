<script lang="ts">
	import type { Snippet } from 'svelte';
	interface Props {
		class?: string;
		wide?: boolean;
		/** The page is one work area: full width and the height left under the header, scrolling inside it. */
		fill?: boolean;
		children: Snippet;
	}

	let { class: className = '', wide = false, fill = false, children }: Props = $props();
</script>

<div class="page-shell {fill ? 'fill px-2 py-2 md:px-3 md:pb-3' : 'px-4 py-3 md:px-6 md:py-4'} {className}" class:wide class:fill>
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
	/* A filled page takes what `main` has left (also under a scope row). Only a window shorter than the
	   minimum scrolls the page. */
	:global(main:has(.page-shell.fill)) { display: flex; flex-direction: column; }
	.page-shell.fill {
		display: flex;
		flex: 1 0 0;
		flex-direction: column;
		max-width: none;
		min-height: 22rem;
	}
	.page-shell.fill > :global(*) { flex-shrink: 0; }
	.page-shell.fill > :global(.page-header) { margin-bottom: 0.5rem; }
	.page-shell:has(> :global(.loading-state--surface)) {
		display: flex;
		flex-direction: column;
		min-height: calc(100dvh - var(--app-header-height));
	}
	.page-shell > :global(.loading-state--surface) { height: auto; }
</style>
