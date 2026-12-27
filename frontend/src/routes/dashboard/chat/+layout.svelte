<script lang="ts">
	import { dev } from '$app/environment';
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();
</script>

{@render children()}

<!-- The image effect settings exist only in development; production builds drop the import. -->
{#if dev}
	{#await import('$lib/components/chat/ImageEffectPanel.svelte') then panel}
		<panel.default />
	{/await}
{/if}
