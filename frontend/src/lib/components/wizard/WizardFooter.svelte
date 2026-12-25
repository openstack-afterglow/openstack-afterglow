<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/vm-wizard';
	import RichText from '$lib/i18n/RichText.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import type { FlavorComposerController } from '$lib/stores/flavorComposer';

	let { imageDisplay, flavorDisplay, step, totalSteps, canPrev, canNext, composer, windowsUnsupported = false, createLabel, busy = false,
		onCancel, onPrev, onNext, onDeploy }: {
		imageDisplay?: string | null;
		flavorDisplay?: string | null;
		step: number;
		totalSteps: number;
		canPrev: boolean;
		canNext: boolean;
		composer?: FlavorComposerController;
		windowsUnsupported?: boolean;
		/** Defaults to the VM creation action. */
		createLabel?: string;
		/** The last step has been sent and is waiting for an answer. */
		busy?: boolean;
		onCancel: () => void;
		onPrev: () => void;
		onNext: () => void;
		onDeploy: () => void;
	} = $props();

	const isLast = $derived(step === totalSteps);
	const composing = $derived($composer?.mode === 'compose');
	const canSaveComposition = $derived.by(() => { $composer; return composer?.canSave() ?? false; });
</script>

{#if windowsUnsupported && step > 1 && step < totalSteps - 1}
	<div data-testid="windows-unsupported-footer"><Alert tone="danger">{t('config.windows.unsupported')}</Alert></div>
{/if}

<div class="wizard-footer sticky bottom-0 z-20 flex flex-none items-center justify-between flex-wrap gap-3 px-4 py-3 md:px-8 md:py-4 bg-[var(--color-surface-base)] border-t border-[var(--color-line)]">
	<!-- selection chips strip -->
	<div class="hidden md:flex flex-wrap items-center gap-2 text-xs text-ink-2 min-w-0">
		{#if imageDisplay}
			<span class="pick"><RichText segments={t.rich('footer.image', { name: imageDisplay })} classes={{ strong: 'text-ink-2 font-mono font-medium' }} /></span>
		{/if}
		{#if flavorDisplay}
			<span class="pick"><RichText segments={t.rich('footer.flavor', { name: flavorDisplay })} classes={{ strong: 'text-ink-2 font-mono font-medium' }} /></span>
		{/if}
	</div>

	<!-- nav buttons -->
	<div class="flex items-center justify-end gap-2 w-full md:w-auto md:ml-auto flex-shrink-0" data-tour="wizard-nav">
		<button
			data-tour="wizard-cancel"
			onclick={onCancel}
			class="wizard-cancel order-2 md:order-none px-4 py-2 text-sm text-ink-2 hover:text-red-400 border border-line-2 hover:border-red-900/60 hover:bg-red-950/20 rounded-lg transition-all"
		>{t('footer.cancel')}</button>
		{#if canPrev}
			<button
				data-tour="wizard-prev"
				onclick={onPrev}
				class="wizard-prev order-1 md:order-none px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors flex items-center gap-1"
			>{t('footer.previous')}</button>
		{/if}
		{#if !isLast}
			<span class="order-3 md:order-none" data-tour="wizard-next">
				{#if composing}
					<Button onclick={() => { void composer?.save(); }} disabled={!canSaveComposition} ariaBusy={$composer?.saving}>{#if $composer?.saving}<LoadingState variant="control" label={t('composer.saving')} />{:else}{t('composer.saveContinue')}{/if}</Button>
				{:else}
					<Button onclick={onNext} disabled={!canNext}>{t('footer.next')}</Button>
				{/if}
			</span>
		{:else}
			<span class="order-3 md:order-none" data-tour="wizard-next"><Button onclick={onDeploy} disabled={!canNext} ariaBusy={busy}>{createLabel ?? t('footer.create')}</Button></span>
		{/if}
	</div>
</div>

<style>
  .pick {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    overflow-wrap: anywhere;
    padding: 3px 10px;
    border-radius: 6px;
    background: var(--color-surface-sunken);
    border: 1px solid var(--color-line);
  }
	.wizard-footer {
		padding-bottom: max(0.75rem, env(safe-area-inset-bottom));
	}
	@media (min-width: 768px) {
		.wizard-footer {
			padding-bottom: max(1rem, env(safe-area-inset-bottom));
		}
	}
</style>
