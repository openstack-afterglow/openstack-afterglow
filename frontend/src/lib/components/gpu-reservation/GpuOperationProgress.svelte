<script lang="ts">
	import { Alert, Button, StepProgress } from '$lib/components/ui';
	import type { StepProgressStatus } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { operationSteps, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
	import { operationSubject, operationView } from '$lib/utils/gpuOperationView';
	import { operationStepLabel } from '$lib/utils/residentState';

	/** The large form of the progress card, inside the wizard. Both read the same operation; the panel shows its title. */
	let { operation, now, ondetail, onanother, onclose }: {
		operation: GpuOperation;
		now: number;
		ondetail: () => void;
		onanother: () => void;
		onclose: () => void;
	} = $props();
	const view = $derived(operationView(operation, now));
	const subject = $derived(operationSubject(operation));
	const steps = $derived(operationSteps(operation.kind).map((step) => ({ id: step, label: operationStepLabel(step, operation.kind === 'link') })));
	const status = $derived<StepProgressStatus>(operation.state === 'done' ? 'done' : view.tone === 'danger' ? 'failed' : 'running');
	/** Nothing goes on any more, so closing no longer needs an explanation and the instance is the next thing to see. */
	const finished = $derived(operation.finishedAt !== null);
	const background = $derived(subject === 'external' ? t('progress.background.external') : subject === 'link' ? t('progress.background.link') : t('progress.background'));
	const another = $derived(subject === 'external' ? t('progress.anotherExternal') : subject === 'link' ? t('progress.anotherLink') : t('progress.another'));
</script>

<div class="flex h-full min-h-0 flex-col" data-tour="gpu-create-progress" data-state={operation.state}>
	<div class="flex min-h-0 flex-1 flex-col overflow-y-auto p-4 md:p-8">
		<section class="motion-enter m-auto w-full max-w-xl" aria-label={t('dock.steps')}>
			<p class="break-words text-xl font-semibold {view.tone === 'success' ? 'text-state-success-text' : 'text-ink-0'}" role="status" aria-live="polite" aria-atomic="true">{view.headline}</p>
			<p class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-2">
				<span>{t('dock.position', { current: view.position, total: view.total })}</span>
				<span class="tabular-nums">{view.elapsed}</span>
			</p>
			{#if view.message}
				<Alert class="mt-4" flat tone={view.alert}>
					<p>{view.message}</p>
					{#if view.action}<p class="mt-1">{view.action}</p>{/if}
				</Alert>
			{/if}
			<StepProgress {steps} current={operation.step} {status} label={t('dock.steps')} class="mt-8" />
			{#if !finished}<p class="mt-6 text-sm text-ink-2">{background}</p>{/if}
		</section>
	</div>
	<div class="flex flex-none flex-wrap items-center justify-end gap-2 border-t border-line bg-surface-base px-4 py-3 md:px-8 md:py-4">
		<Button variant="secondary" onclick={onanother}>{another}</Button>
		{#if operation.state !== 'gone' && !finished}<Button variant="secondary" onclick={ondetail}>{tr('detail.action')}</Button>{/if}
		<span data-tour="gpu-create-close"><Button variant={finished && operation.state !== 'gone' ? 'secondary' : 'primary'} onclick={onclose}>{finished ? tc('actions.close') : t('progress.close')}</Button></span>
		{#if operation.state !== 'gone' && finished}<Button variant="primary" onclick={ondetail}>{tr('detail.action')}</Button>{/if}
	</div>
</div>
