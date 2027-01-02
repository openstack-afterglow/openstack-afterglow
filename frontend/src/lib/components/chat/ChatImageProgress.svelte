<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-studio';
	import { Button } from '$lib/components/ui';
	import ImageEffectBox from './ImageEffectBox.svelte';
	import type { ImageGenerationState } from './chatActivityPresentation';

	let { phase, ratio = 1, reason, onRetry }: {
		phase: ImageGenerationState['phase'];
		ratio?: number;
		reason?: ImageGenerationState['reason'];
		/** Regenerate the reply; absent while a run is active or not allowed. */
		onRetry?: () => void;
	} = $props();
	const detail = $derived(reason?.message ?? (reason?.code ? t('imageEffect.errorCode', { code: reason.code }) : undefined));
</script>

<!-- No percentage: the run journal reports only that the call is waiting, running or over. -->
<div class="image-progress" class:canceled={phase === 'canceled'} data-image-progress={phase} role={phase === 'canceled' ? 'status' : undefined}>
	{#if phase === 'canceled'}
		{t('imageProgress.canceled')}
	{:else}
		<ImageEffectBox generating {ratio} maxHeight="55dvh" waitingText={phase === 'queued' ? t('imageProgress.queued') : undefined}
			failure={phase === 'failed' ? { title: t('imageProgress.failed'), detail } : null}>
			{#snippet actions()}
				{#if onRetry}<Button variant="secondary" size="sm" onclick={onRetry}>{t('imageStudio.retry')}</Button>{/if}
			{/snippet}
		</ImageEffectBox>
	{/if}
</div>

<style>
	.image-progress { min-inline-size: 0; margin-block: .5rem; }
	.canceled { padding: .75rem; border: 1px solid var(--color-line); border-radius: .6rem; color: var(--color-ink-1); font-size: var(--type-support); text-align: center; overflow-wrap: anywhere; }
</style>
