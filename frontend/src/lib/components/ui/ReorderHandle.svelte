<script lang="ts">
	import { t } from '$lib/i18n/ns/common';

	/** Grip inside a `reorderable` item: drags by touch or mouse, and picks up with Space/Enter. */
	let { name, disabled = false }: { name: string; disabled?: boolean } = $props();
	const helpId = $props.id();
</script>

<button
	type="button"
	class="reorder-handle"
	data-reorder-handle
	aria-label={t('reorder.handle', { name })}
	aria-describedby={helpId}
	aria-disabled={disabled}
	title={t('reorder.help')}
>
	<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
		<circle cx="6" cy="4" r="1.2" /><circle cx="10" cy="4" r="1.2" /><circle cx="6" cy="8" r="1.2" />
		<circle cx="10" cy="8" r="1.2" /><circle cx="6" cy="12" r="1.2" /><circle cx="10" cy="12" r="1.2" />
	</svg>
</button>
<span id={helpId} hidden>{t('reorder.help')}</span>

<style>
	.reorder-handle {
		display: grid;
		place-items: center;
		flex-shrink: 0;
		width: var(--control-height);
		height: var(--control-height);
		border-radius: var(--radius-md);
		color: var(--color-ink-2);
		cursor: pointer;
		touch-action: none;
	}
	.reorder-handle:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.reorder-handle[aria-disabled='true'] { color: var(--color-ink-3); cursor: default; }
	@media (pointer: coarse) {
		.reorder-handle { width: var(--control-touch-height); height: var(--control-touch-height); }
	}
</style>
