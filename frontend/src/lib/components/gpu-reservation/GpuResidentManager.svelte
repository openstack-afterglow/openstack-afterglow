<script lang="ts">
	import { SvelteMap } from 'svelte/reactivity';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Field, SelectInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import type { NetworkInfo } from '$lib/types/networks';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import GpuResidentCreateForm from './GpuResidentCreateForm.svelte';
	import GpuResidentList from './GpuResidentList.svelte';

	interface Props {
		residents: ResidentInstance[];
		canManage: boolean;
		loading: boolean;
		onchanged: () => void | Promise<void>;
	}
	let { residents, canManage, loading, onchanged }: Props = $props();
	const id = $props.id();
	const scope = $derived(sessionScopeKey($auth));
	const authorized = $derived(canManage && $authReady && !$logoutInProgress && !$projectSwitching);
	const projects = $derived.by(() => {
		const { availableProjects, projectId, projectName } = $auth;
		if (!projectId || availableProjects.some(project => project.id === projectId)) return availableProjects;
		return [{ id: projectId, name: projectName || projectId }, ...availableProjects];
	});
	let requested = $state<{ scope: string; id: string } | null>(null);
	const projectId = $derived(requested?.scope === scope && projects.some(project => project.id === requested?.id)
		? requested.id : $auth.projectId ?? projects[0]?.id ?? '');
	const catalogs = $derived.by(() => {
		if (!authorized || !scope) return null;
		return new SvelteMap<string, { flavors: FlavorOption[]; images: ImageInfo[]; networks: NetworkInfo[] }>();
	});
	let saving = $state(false);
	let removing = $state<string | null>(null);
	let removeError = $state<{ scope: string; message: string } | null>(null);

	async function remove(resident: ResidentInstance): Promise<void> {
		const { token, projectId } = $auth;
		const owner = scope;
		if (!authorized || !token || !projectId || removing || resident.status === 'removing') return;
		removing = resident.resident_id;
		try {
			if (!(await confirmDialog(tr('resident.removeConfirm', { name: resident.name }), { requiredText: resident.name }))) return;
			if (!authorized || scope !== owner || !$auth.token) return;
			removeError = null;
			await apiMut(tr('resident.remove'), () => withLocalizedReservationErrors(() => api.delete(
				`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(resident.resident_id)}`,
				$auth.token!,
				projectId,
			)), { successMessage: tr('resident.removed') });
			if (scope === owner) await onchanged();
		} catch (caught) {
			if (scope === owner) removeError = { scope: owner, message: reservationErrorText(caught, tr('error.generic')) };
		} finally {
			removing = null;
		}
	}
</script>

{#if canManage}
	<section aria-labelledby={`${id}-title`} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div>
			<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{tr('resident.title')}</h2>
			<p class="mt-1 max-w-3xl text-sm text-ink-2">{tr('resident.description')}</p>
		</div>
		{#if removeError?.scope === scope}<Alert flat tone="danger">{removeError.message}</Alert>{/if}
		<GpuResidentList {residents} {projects} catalogs={catalogs ?? new Map()} {loading} {removing} onremove={remove} />

		<div class="space-y-4 border-t border-line pt-5">
			<div>
				<h3 id={`${id}-create`} class="font-medium text-ink-0">{tr('resident.add')}</h3>
				<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('create.help')}</p>
			</div>
			<Field label={t('column.project')} for={`${id}-project`} required>
				<SelectInput id={`${id}-project`} name="project_id" value={projectId} required disabled={!authorized || saving || projects.length === 0} onchange={(event) => {
					if (event.currentTarget instanceof HTMLSelectElement) requested = { scope, id: event.currentTarget.value };
				}}>
					{#if projects.length === 0}<option value="">{t('create.noProjects')}</option>{/if}
					{#each projects as project (project.id)}<option value={project.id}>{project.name}</option>{/each}
				</SelectInput>
			</Field>
			{#if authorized && $auth.token && projectId && catalogs}
				{#key JSON.stringify([scope, projectId])}
					<GpuResidentCreateForm {projectId} {loading} labelledBy={`${id}-create`} {onchanged} bind:saving oncatalog={(catalog) => catalogs?.set(projectId, catalog)} />
				{/key}
			{/if}
		</div>
	</section>
{/if}
