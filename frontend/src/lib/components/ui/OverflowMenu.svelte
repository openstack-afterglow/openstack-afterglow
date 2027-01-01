<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import ActionMenu from './ActionMenu.svelte';

	/**
	 * The one "more" menu at the end of a page header or toolbar. It holds settings and secondary actions.
	 * Buttons fill the row; an action that opens something else calls `close` first.
	 */
	interface Props {
		label?: string;
		class?: string;
		children: Snippet<[close: () => void]>;
	}
	let { label, class: className = '', children }: Props = $props();
	let open = $state(false);
	const close = () => { open = false; };
</script>

<ActionMenu {open} trigger="outline" menuClass="overflow-menu {className}" ariaLabel={label ?? t('actionMenu.more')} onopen={() => (open = true)} onclose={close}>
	<div class="overflow-menu-items">{@render children(close)}</div>
</ActionMenu>

<style>
	.overflow-menu-items { display: flex; flex-direction: column; gap: 0.25rem; padding: 0.25rem 0.5rem; }
	.overflow-menu-items > :global(.btn),
	.overflow-menu-items > :global(.tutorial-start),
	.overflow-menu-items > :global(.tutorial-start > .btn) { width: 100%; justify-content: flex-start; }
	.overflow-menu-items > :global(.btn),
	.overflow-menu-items > :global(.tutorial-start > .btn) { border-color: transparent; background: transparent; color: var(--color-ink-0); }
	.overflow-menu-items > :global(.btn:hover:not(:disabled)),
	.overflow-menu-items > :global(.tutorial-start > .btn:hover:not(:disabled)) { background: color-mix(in oklab, var(--color-ink-0) 8%, transparent); }
</style>
