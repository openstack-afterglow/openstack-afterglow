<script lang="ts">
	import { t } from '$lib/i18n/ns/vm-wizard';
	import RichText from '$lib/i18n/RichText.svelte';
	import { experiencePresentation } from '$lib/utils/experiencePresentation';
	import type { ExperienceContext } from '$lib/utils/experience';
	import type { ExperienceMessageMetadata } from '$lib/i18n/experienceMessages';
	let { title, step, totalSteps, stepName, adminMode = false, adminProjectName = null, onReset, onClose, experience, experienceMessage }: {
		/** Defaults to the VM creation title. */
		title?: string;
		step: number;
		totalSteps: number;
		stepName: string;
		adminMode?: boolean;
		adminProjectName?: string | null;
		onReset: () => void;
		onClose: () => void;
		experience?: ExperienceContext;
		experienceMessage?: ExperienceMessageMetadata;
	} = $props();
</script>

<!-- Shown in the header row of the panel, beside its close button. -->
<div class="flex min-w-0 items-center justify-between gap-3">
	<div class="min-w-0">
		<h1 class="text-lg font-bold leading-tight text-ink-0 [overflow-wrap:anywhere]">
			{title ?? t('header.title')}
			{#if adminMode}
				<span class="text-sm font-normal text-warm-text ml-2">{t('header.adminProject', { name: adminProjectName ?? '' })}</span>
			{/if}
		</h1>
		<div use:experiencePresentation={{ context: experience, message: experienceMessage, state: 'ready', step }} class="step-progress text-[12.5px] text-ink-2 font-mono uppercase tracking-[0.06em] mt-0.5">
			<RichText segments={t.rich('header.step', { step, total: totalSteps, name: stepName })} classes={{ strong: 'font-semibold' }} />
		</div>
	</div>
	<div class="flex flex-none items-center">
		<button
			onclick={onReset}
			class="min-h-9 rounded-md px-2 text-xs text-ink-2 transition-colors hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)]"
		>{t('header.reset')}</button>
		<!-- 닫기는 SlidePanel(`[data-slide-panel-close]`)과 하단 푸터 취소가 담당한다.
		     헤더에 또 두면 위저드 전 구간에서 닫기 컨트롤이 두 개 보인다. -->
	</div>
</div>

<style>
  .step-progress :global(strong) {
    color: var(--color-warm);
  }
</style>
