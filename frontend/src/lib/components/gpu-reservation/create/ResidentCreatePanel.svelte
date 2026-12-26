<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { beforeNavigate, goto } from '$app/navigation';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import { Alert, Button } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import FlavorComposer from '$lib/components/wizard/FlavorComposer.svelte';
	import SelectImage from '$lib/components/wizard/SelectImage.svelte';
	import WizardFooter from '$lib/components/wizard/WizardFooter.svelte';
	import WizardHeader from '$lib/components/wizard/WizardHeader.svelte';
	import WizardStepper from '$lib/components/wizard/WizardStepper.svelte';
	import { t } from '$lib/i18n/ns/gpu-create';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t as tcommon } from '$lib/i18n/ns/common';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { t as tn } from '$lib/i18n/ns/gpu-reservation';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import type { Project } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
	import { createResidentDraft, type ResidentStep } from '$lib/stores/residentCreate.svelte';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { operationView } from '$lib/utils/gpuOperationView';
	import { enter } from '$lib/utils/motion';
	import GpuOperationProgress from '../GpuOperationProgress.svelte';
	import ExternalServerStep from './ExternalServerStep.svelte';
	import ResidentChecks from './ResidentChecks.svelte';
	import ResidentDiskStep from './ResidentDiskStep.svelte';
	import ResidentInstanceStep from './ResidentInstanceStep.svelte';
	import ResidentMethodStep from './ResidentMethodStep.svelte';
	import ResidentNetworkStep from './ResidentNetworkStep.svelte';
	import ResidentReviewStep from './ResidentReviewStep.svelte';

	let { projects, projectId, residents, vpnAvailable = false, vpnOnlyAvailable = false, managementAccount, managementPublicKey, externalEnabled = false, externalSetupCommand, setupAvailable = false, onclose, onaccepted, ondetail }: {
		projects: Project[];
		projectId: string;
		residents: ResidentInstance[];
		vpnAvailable?: boolean;
		vpnOnlyAvailable?: boolean;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
		externalEnabled?: boolean;
		externalSetupCommand?: string | null;
		setupAvailable?: boolean;
		onclose: () => void;
		onaccepted: () => void;
		ondetail: (id: string) => void;
	} = $props();

	const STEP_SWAP_OFFSET_PX = 16;
	const draft = createResidentDraft({
		// The wizard keeps the project it was opened with; the person changes it in the first step.
		// svelte-ignore state_referenced_locally
		projectId,
		managementAccount: () => managementAccount,
		residents: () => residents,
		vpnAvailable: () => vpnAvailable,
		vpnOnlyAvailable: () => vpnOnlyAvailable,
		externalSetupCommand: () => externalSetupCommand,
		setupAvailable: () => setupAvailable,
		onaccepted: () => onaccepted(),
	});
	const operation = $derived(draft.submitted ? gpuOperations.find(draft.submitted) : null);
	/** The setup command did everything: there is nothing left to go on to. */
	const added = $derived(draft.management === 'external' ? draft.externalSetup.setup?.resident_id ?? null : null);
	/** Nothing is created when a server is added. The name of the panel stays, so that it is not announced again. */
	const title = $derived(draft.management === 'external' ? te('submit') : t('title'));
	const labels = $derived(draft.steps.map((step) => stepLabel(step)));
	let stepDirection = $state<1 | -1>(1);
	let previousIndex = 0;
	let now = $state(Date.now());
	let leaving = false;
	let body = $state<HTMLElement | null>(null);

	function stepLabel(step: ResidentStep): string {
		return step === 'server' ? te('step') : t(`step.${step}`);
	}

	$effect.pre(() => {
		const index = draft.index;
		if (index !== previousIndex) stepDirection = index < previousIndex ? -1 : 1;
		previousIndex = index;
	});
	let shownStep: ResidentStep = 'method';
	$effect(() => {
		const step = draft.step;
		// Tutorials follow the same event as in the VM wizard. Steps are numbered as in the managed sequence.
		window.dispatchEvent(new CustomEvent('afterglow:wizard-step', { detail: { step: draft.index + 1 } }));
		if (step === shownStep) return;
		shownStep = step;
		// The control that was used is gone: continue reading at the top of the new step.
		void tick().then(() => {
			body?.focus({ preventScroll: true });
			body?.scrollIntoView?.({ block: 'nearest' });
		});
	});
	$effect(() => {
		if (!operation || operation.finishedAt !== null) return;
		const timer = setInterval(() => { now = Date.now(); }, 1000);
		return () => clearInterval(timer);
	});

	const unsaved = (): boolean => draft.dirty || draft.saving;
	function confirmLeave(): Promise<boolean> {
		return confirmDialog(draft.saving ? t('leave.saving') : t('leave.confirm'), { confirmLabel: t('leave.action') });
	}
	async function close(): Promise<void> {
		if (unsaved() && !(await confirmLeave())) return;
		leaving = true;
		onclose();
	}
	async function reset(): Promise<void> {
		if (draft.saving || draft.dirty && !(await confirmLeave())) return;
		draft.reset();
	}
	beforeNavigate((navigation) => {
		if (leaving || !unsaved()) return;
		navigation.cancel();
		// A closing tab shows the browser's own question.
		if (navigation.willUnload) return;
		const target = navigation.to?.url;
		void confirmLeave().then((agreed) => {
			if (!agreed) return;
			leaving = true;
			if (navigation.type === 'popstate') history.go(navigation.delta);
			else if (target) void goto(target);
		});
	});

	onMount(() => {
		void draft.load();
		return gpuOperations.hold();
	});
	onDestroy(() => draft.destroy());
</script>

{#snippet header()}
	{#if operation}
		<h1 class="text-lg font-bold leading-tight text-ink-0">{operationView(operation, now).title}</h1>
		<p class="mt-0.5 text-sm text-ink-2 [overflow-wrap:anywhere]">{operation.name}</p>
	{:else}
		<WizardHeader {title} step={draft.index + 1} totalSteps={draft.steps.length} stepName={labels[draft.index]} onReset={() => void reset()} onClose={() => void close()} />
	{/if}
{/snippet}

<SlidePanel {header} onClose={() => void close()} ariaLabel={t('title')} dataTour="gpu-create-panel" width="w-full md:w-[75vw] max-w-4xl">
	<div class="flex h-full min-h-0 flex-col bg-surface-canvas">
		{#if operation}
			<GpuOperationProgress {operation} {now} onclose={() => void close()} onanother={() => draft.reset()} ondetail={() => { if (operation) ondetail(operation.id); }} />
		{:else}
			<div class="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 md:p-8">
				{#if draft.submitted}
					<Alert tone="info">
						{tn('resident.added')}
						{#snippet actions()}<Button variant="secondary" onclick={() => void close()}>{tw('footer.cancel')}</Button>{/snippet}
					</Alert>
				{:else}
					<div data-tour="gpu-create-stepper">
						<WizardStepper cur={draft.index + 1} totalSteps={draft.steps.length} stepLabels={labels} goTo={(step) => draft.goTo(draft.steps[step - 1])} />
					</div>
					<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
					<div bind:this={body} class="mb-8 outline-none" role="group" aria-label={labels[draft.index]} tabindex="-1" data-tour="gpu-create-body" data-step={draft.step}>
						{#key draft.step}
							<div in:enter={{ x: STEP_SWAP_OFFSET_PX * stepDirection, y: 0 }}>
								{#if draft.step === 'method'}
									<ResidentMethodStep {draft} {projects} {externalEnabled} />
								{/if}
								{#if draft.loading}
									<LoadingState variant="section" class="mt-5" label={tw('panel.loading')} />
								{:else if draft.failed}
									<Alert class="mt-5" tone="danger">
										{draft.management === 'linked' ? tr('management.instancesFailed') : tr('create.optionsFailed')}
										{#snippet actions()}<Button variant="danger-outline" size="sm" onclick={() => void draft.load()}>{tw('panel.retry')}</Button>{/snippet}
									</Alert>
								{:else if draft.step === 'image'}
									<SelectImage images={draft.images} selectedId={draft.image?.id ?? null} selectedFlavor={draft.flavor} onSelect={(id) => draft.selectImage(id)} />
								{:else if draft.step === 'flavor'}
									<div class="space-y-4">
										<ResidentChecks {draft} />
										<p class="text-sm text-ink-2">{tr('create.gpuRequired')}</p>
										<FlavorComposer controller={draft.composer} gpuOnly flavors={draft.gpuFlavors} selectedId={draft.flavor?.id ?? null} selectedName={draft.flavor?.name}
											onSelect={(id) => draft.selectFlavor(id)} quota={draft.quota} bootVolumeSizeGb={draft.disk || 0}
											refreshing={draft.refreshing} refreshError={draft.refreshError} onRefresh={draft.refreshFlavors} />
									</div>
								{:else if draft.step === 'network'}
									<ResidentNetworkStep {draft} {vpnAvailable} {vpnOnlyAvailable} {managementAccount} {managementPublicKey} />
								{:else if draft.step === 'disk'}
									<ResidentDiskStep {draft} />
								{:else if draft.step === 'instance'}
									<ResidentInstanceStep {draft} {managementAccount} {managementPublicKey} />
								{:else if draft.step === 'server'}
									<ExternalServerStep {draft} {managementAccount} {managementPublicKey} />
								{:else if draft.step === 'review'}
									<ResidentReviewStep {draft} {projects} />
								{/if}
							</div>
						{/key}
					</div>
				{/if}
			</div>
			{#if added}
				<div class="flex flex-none flex-wrap items-center justify-end gap-2 border-t border-line bg-surface-base px-4 py-3 md:px-8 md:py-4">
					<Button variant="secondary" onclick={() => draft.reset()}>{to('progress.anotherExternal')}</Button>
					<Button variant="secondary" onclick={() => void close()}>{tcommon('actions.close')}</Button>
					<Button variant="primary" onclick={() => { if (added) ondetail(added); }}>{tr('detail.action')}</Button>
				</div>
			{:else if !draft.submitted}
				<p class="px-4 pb-2 text-sm text-ink-2 md:px-8" role="status" aria-live="polite">
					{#if draft.saving}{t('sending')}{:else if draft.missing && !draft.loading && !draft.failed && !draft.blocks.length}{draft.missing === 'server' ? te('missing') : draft.missing === 'rebootName' ? te('reboot.confirm') : t(`missing.${draft.missing}`)}{/if}
				</p>
				<WizardFooter
					imageDisplay={draft.image?.name ?? null}
					flavorDisplay={draft.flavor ? consumerFlavorLabel(draft.flavor) : null}
					step={draft.index + 1}
					totalSteps={draft.steps.length}
					canPrev={draft.index > 0 && !draft.saving}
					canNext={draft.canNext}
					composer={draft.step === 'flavor' && !draft.loading && !draft.failed ? draft.composer : undefined}
					createLabel={draft.management === 'linked' ? tr('management.link') : draft.management === 'external' ? te('submit') : t('submit')}
					busy={draft.saving}
					onCancel={() => void close()}
					onPrev={() => draft.previous()}
					onNext={() => draft.next()}
					onDeploy={() => void draft.submit()}
				/>
			{/if}
		{/if}
	</div>
</SlidePanel>
