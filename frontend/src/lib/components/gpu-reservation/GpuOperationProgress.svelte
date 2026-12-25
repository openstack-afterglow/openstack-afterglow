<script lang="ts">
	import { Alert, Button, ProvisionPipeline, StepProgress } from '$lib/components/ui';
	import type { PipelineStage, StepProgressStatus } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { operationSteps, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
	import { operationIcon, operationView } from '$lib/utils/gpuOperationView';
	import { operationStepLabel } from '$lib/utils/residentState';

	/** The large form of the progress card, inside the wizard. Both read the same operation. */
	let { operation, now, ondetail, onanother, onclose }: {
		operation: GpuOperation;
		now: number;
		ondetail: () => void;
		onanother: () => void;
		onclose: () => void;
	} = $props();
	const view = $derived(operationView(operation, now));
	const stages = $derived<PipelineStage[]>(operationSteps(operation.kind).map((step) => ({ id: step, label: operationStepLabel(step), icon: operationIcon(step) })));
	const status = $derived<StepProgressStatus>(operation.state === 'done' ? 'done' : view.tone === 'danger' ? 'failed' : 'running');
</script>

<div class="mb-6">
	<h1 class="text-xl font-bold text-ink-0">{view.title}</h1>
	<p class="mt-1 break-words text-sm text-ink-2">{operation.name}</p>
</div>
<div data-tour="gpu-create-progress">
	<section class="motion-enter mb-6 rounded-xl border border-line-2 bg-surface-base p-4 md:p-6">
		<ProvisionPipeline {stages} current={operation.step} {status} label={t('dock.steps')} decorative class="mb-5" />
		<div class="mt-2 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-2">
			<span>{t('dock.position', { current: view.position, total: view.total })}</span>
			<span class="tabular-nums">{view.elapsed}</span>
		</div>
		<p class="mt-3 text-sm font-medium text-ink-0" role="status" aria-live="polite" aria-atomic="true">{view.headline}</p>
		{#if view.message}
			<Alert class="mt-3" flat tone={view.alert}>
				<p>{view.message}</p>
				{#if view.action}<p class="mt-1">{view.action}</p>{/if}
			</Alert>
		{/if}
		<StepProgress steps={stages} current={operation.step} {status} label={t('dock.steps')} class="mt-5" />
	</section>
	<p class="mb-4 text-sm text-ink-2">{t('progress.background')}</p>
	<div class="flex flex-wrap gap-2">
		<span data-tour="gpu-create-close"><Button variant="primary" onclick={onclose}>{t('progress.close')}</Button></span>
		{#if operation.state !== 'gone'}<Button variant="secondary" onclick={ondetail}>{tr('detail.action')}</Button>{/if}
		<Button variant="secondary" onclick={onanother}>{t('progress.another')}</Button>
	</div>
</div>
