<script lang="ts">
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as td } from '$lib/i18n/ns/drover';
	import { t } from '$lib/i18n/ns/drover-pages';
	import { K3S_CREATE_STEPS, K3S_DELETE_STEPS, k3sProgressState } from '$lib/components/k3sSteps';
	import { elapsedText } from '$lib/operations/view';
	import { k3sOperations } from '$lib/stores/k3sOperations.svelte';
	import OperationCard from './OperationCard.svelte';

	type Entry = (typeof k3sOperations.entries)[number];
	let { entry, folded, ontoggle }: { entry: Entry; folded: boolean; ontoggle: () => void } = $props();
	const progress = $derived(entry.progress);
	const stages = $derived(progress.mode === 'delete' ? K3S_DELETE_STEPS : K3S_CREATE_STEPS);
	const position = $derived(k3sProgressState(progress.step, progress.stepTimings, stages));
	const stage = $derived(stages.findIndex((item) => item.id === position.current));
	const waiting = $derived(stages[stage]?.label || td('steps.prepare'));
	const headline = $derived(progress.step === 'completed' ? td('steps.completed')
		: progress.step === 'failed' ? folded ? tc('stepProgress.failed') : progress.error || td('progress.unknownError')
			: progress.uncertain ? t('progress.unknown') : folded ? waiting : progress.msg || waiting);
</script>

<OperationCard title={progress.mode === 'delete' ? t('cluster.deleteTitle') : t('cluster.createTitle')} name={entry.name} {headline}
	tone={progress.step === 'completed' ? 'success' : progress.step === 'failed' ? 'danger' : progress.uncertain ? 'warning' : 'info'}
	active={!progress.isTerminal && !progress.uncertain} state={progress.step || 'running'}
	steps={stage >= 0 ? { position: stage + 1, total: stages.length } : null} elapsed={elapsedText(progress.elapsedSeconds * 1000)}
	{folded} {ontoggle} foldLabel={t('progress.minimize')} unfoldLabel={t('progress.expand')}
	ondismiss={progress.isTerminal ? () => k3sOperations.dismiss(entry.id) : undefined} dismissLabel={t('actions.close')}
	onretry={!progress.isTerminal && progress.uncertain ? () => { void k3sOperations.refresh(); } : undefined} retryLabel={t('clusterError.reload')}
	ondetails={() => { progress.visible = true; }} detailsLabel={t('actions.details')} />
