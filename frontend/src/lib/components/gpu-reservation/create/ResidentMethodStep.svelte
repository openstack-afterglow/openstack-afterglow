<script lang="ts">
	import { Field, SelectInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-create';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import type { Project } from '$lib/stores/auth';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import type { ResidentManagement } from '$lib/types/gpuReservation';
	import { residentManagementLabel } from '$lib/utils/residentStatus';
	import ResidentPowerChoice from '../ResidentPowerChoice.svelte';
	import ResidentChecks from './ResidentChecks.svelte';

	let { draft, projects, externalEnabled = false }: { draft: ResidentDraft; projects: Project[]; externalEnabled?: boolean } = $props();
	const id = $props.id();
	const choices: readonly ResidentManagement[] = ['managed', 'linked', 'external'];
	const help = (choice: ResidentManagement): string => choice === 'managed' ? t('method.managedHelp')
		: choice === 'linked' ? t('method.linkedHelp') : externalEnabled ? te('methodHelp') : te('disabled');
</script>

<div class="space-y-5">
	<ResidentPowerChoice mode={draft.powerMode} onselect={draft.selectPowerMode} onDemandAvailable={draft.management === 'managed'} />
	{#if draft.management !== 'managed'}<p class="text-sm text-ink-2">{tr('power.unsupported')}</p>{:else if draft.powerMode === 'on_demand'}<p class="text-sm text-ink-2">{tr('power.gpuHeld')}</p>{/if}
	<Field label={tr('column.project')} for={`${id}-project`} help={draft.management === 'external' ? te('projectHelp') : draft.management === 'linked' ? t('method.projectLinkedHelp') : t('method.projectHelp')} required>
		<SelectInput id={`${id}-project`} name="project_id" value={draft.projectId} required disabled={projects.length === 0} onchange={(event) => {
			if (event.currentTarget instanceof HTMLSelectElement) draft.selectProject(event.currentTarget.value);
		}}>
			{#if projects.length === 0}<option value="">{tr('create.noProjects')}</option>{/if}
			{#each projects as project (project.id)}<option value={project.id}>{project.name}</option>{/each}
		</SelectInput>
	</Field>
	<fieldset class="min-w-0" data-tour="gpu-create-method">
		<legend class="mb-2 text-sm font-medium text-ink-0">{t('method.title')}</legend>
		<div class="grid gap-3">
			{#each choices as choice (choice)}
				<label class="flex min-w-0 cursor-pointer items-start gap-3 rounded-lg border p-4 {draft.management === choice ? 'border-accent bg-surface-selected' : 'border-line bg-surface-base'}">
					<input type="radio" name={`${id}-management`} value={choice} checked={draft.management === choice} disabled={choice === 'external' && !externalEnabled} class="mt-1 accent-accent" aria-describedby={`${id}-${choice}`} onchange={() => draft.selectManagement(choice)} />
					<span class="min-w-0">
						<span class="block text-sm font-medium text-ink-0">{residentManagementLabel(choice)}</span>
						<span id={`${id}-${choice}`} class="mt-1 block text-sm text-ink-2">{help(choice)}</span>
					</span>
				</label>
			{/each}
		</div>
	</fieldset>
	<ResidentChecks {draft} />
</div>
