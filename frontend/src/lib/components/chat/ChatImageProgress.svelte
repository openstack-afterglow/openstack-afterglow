<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-studio';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { ImageGenerationState } from './chatActivityPresentation';

	let { phase }: { phase: ImageGenerationState['phase'] } = $props();
	const working = $derived(phase === 'queued' || phase === 'running');
	const label = $derived(
		phase === 'queued' ? t('imageProgress.queued')
			: phase === 'running' ? t('imageProgress.running')
				: phase === 'failed' ? t('imageProgress.failed') : t('imageProgress.canceled')
	);
</script>

<!-- No percentage: the run journal reports only that the call is waiting, running or over. -->
<div class="image-progress" class:working class:failed={phase === 'failed'} data-image-progress={phase} role="status" aria-atomic="true">
	{#if working}
		<span class="sweep" aria-hidden="true"></span>
		<LoadingState variant="inline" label="" aria-hidden="true" />
	{/if}
	<span class="label">{label}</span>
</div>

<style>
	.image-progress {
		position: relative;
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.5rem;
		min-inline-size: 0;
		margin-block: 0.5rem;
		padding: 0.75rem;
		border: 1px solid var(--color-line);
		border-radius: 0.6rem;
		color: var(--color-ink-1);
		font-size: var(--type-support);
		text-align: center;
		overflow: hidden;
		overflow-wrap: anywhere;
	}
	.working {
		inline-size: min(16rem, 100%);
		aspect-ratio: 1;
		flex-direction: column;
		background: var(--color-surface-sunken);
	}
	.failed {
		border-color: color-mix(in oklab, var(--color-state-danger) 35%, var(--color-line));
		color: var(--color-state-danger-text);
	}
	.label {
		position: relative;
		min-inline-size: 0;
	}
	.sweep {
		position: absolute;
		inset: 0;
		background: linear-gradient(105deg, transparent 30%, color-mix(in oklab, var(--color-warm) 16%, transparent) 50%, transparent 70%);
		transform: translateX(-100%);
		animation: image-sweep 1.8s linear infinite;
		pointer-events: none;
	}
	@keyframes image-sweep {
		to { transform: translateX(100%); }
	}
	@media (prefers-reduced-motion: reduce) {
		.sweep {
			display: none;
			animation: none;
		}
	}
</style>
