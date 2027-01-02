<script lang="ts">
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();

	/* Replaced at build time, so production never emits the panel chunk. A template `{#if dev}` does not do that. */
	const loadPanel = import.meta.env.DEV ? () => import('$lib/components/chat/ImageEffectPanel.svelte') : null;
</script>

{@render children()}

<!-- The image effect settings exist only in development; production builds drop the import. -->
{#if loadPanel}
	{#await loadPanel() then panel}
		<panel.default />
	{/await}
{/if}
