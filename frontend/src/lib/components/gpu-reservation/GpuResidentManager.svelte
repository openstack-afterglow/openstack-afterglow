<script lang="ts">
	import { SvelteMap } from 'svelte/reactivity';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Field, SelectInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { ResidentInstance, ResidentManagement } from '$lib/types/gpuReservation';
	import type { NetworkInfo } from '$lib/types/networks';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { residentManagementLabel, residentRemovalLabel } from '$lib/utils/residentStatus';
	import GpuResidentCreateForm from './GpuResidentCreateForm.svelte';
	import GpuResidentList from './GpuResidentList.svelte';
	import ResidentPackages from './ResidentPackages.svelte';
	import ResidentProtectionOverview from './ResidentProtectionOverview.svelte';
	import ResidentRemoval from './ResidentRemoval.svelte';

	interface Props {
		residents: ResidentInstance[];
		canManage: boolean;
		loading: boolean;
		onopendetail?: (id: string) => void;
		onchanged: () => void | Promise<void>;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
		vpnAvailable?: boolean;
		vpnOnlyAvailable?: boolean;
	}
	let { residents, canManage, loading, onchanged, onopendetail, managementAccount, managementPublicKey, vpnAvailable = false, vpnOnlyAvailable = false }: Props = $props();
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
	const managementChoices: readonly ResidentManagement[] = ['managed', 'linked'];
	let management = $state<ResidentManagement>('managed');
	let copyFeedback = $state<{ scope: string; field: 'account' | 'publicKey'; copied: boolean } | null>(null);
	let saving = $state(false);
	let removing = $state<string | null>(null);
	let removeError = $state<{ scope: string; message: string } | null>(null);
	let removal = $state<ResidentInstance | null>(null);

	async function copy(field: 'account' | 'publicKey', value: string): Promise<void> {
		const owner = scope;
		let copied = false;
		try {
			await navigator.clipboard.writeText(value);
			copied = true;
		} catch {
			// The displayed value remains selectable if clipboard access is denied.
		}
		if (scope === owner) copyFeedback = { scope: owner, field, copied };
	}

	async function remove(resident: ResidentInstance): Promise<void> {
		const { token, projectId } = $auth;
		const owner = scope;
		if (!authorized || !token || !projectId || removing) return;
		if (resident.management !== 'linked') {
			removal = resident;
			return;
		}
		if (resident.status === 'removing') return;
		removing = resident.resident_id;
		try {
			if (!(await confirmDialog(t('management.unlinkConfirm', { name: resident.name }), { requiredText: resident.name }))) return;
			if (!authorized || scope !== owner || !$auth.token) return;
			removeError = null;
			await apiMut(residentRemovalLabel(resident.management), () => withLocalizedReservationErrors(() => api.delete(
				`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(resident.resident_id)}`,
				$auth.token!,
				projectId,
			)), { successMessage: t('management.unlinked') });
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
		<ResidentRemoval bind:resident={removal} {projects} {onchanged} />
		<GpuResidentList {residents} {projects} catalogs={catalogs ?? new Map()} {loading} {removing} onremove={remove} {onopendetail} />
		{#if authorized && $auth.token && $auth.projectId}<ResidentProtectionOverview {residents} {projects} token={$auth.token} projectId={$auth.projectId} />{/if}

		<div class="space-y-4 border-t border-line pt-5">
			<div>
				<h3 id={`${id}-create`} class="font-medium text-ink-0">{tr('resident.add')}</h3>
				<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('create.help')}</p>
			</div>
			<fieldset class="min-w-0" disabled={!authorized || saving}>
				<legend class="font-medium text-ink-0">{t('management.label')}</legend>
				<div class="flex flex-wrap gap-x-4">
					{#each managementChoices as choice (choice)}
						<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-0">
							<input type="radio" name={`${id}-management`} value={choice} bind:group={management} class="accent-accent" />
							{residentManagementLabel(choice)}
						</label>
					{/each}
				</div>
			</fieldset>
			{#if authorized && managementAccount && managementPublicKey}
				<div class="min-w-0 space-y-2 border-y border-line py-3">
					<p class="text-sm text-ink-2">{management === 'linked'
						? t('management.linkedHelp', { account: managementAccount })
						: t('management.managedHelp', { account: managementAccount })}</p>
					<dl class="space-y-2">
						{@render copyValue('account', t('management.account'), t('management.copyAccount'), managementAccount)}
						{@render copyValue('publicKey', t('management.publicKey'), t('management.copyPublicKey'), managementPublicKey)}
					</dl>
				</div>
			{/if}
			<Field label={t('column.project')} for={`${id}-project`} required>
				<SelectInput id={`${id}-project`} name="project_id" value={projectId} required disabled={!authorized || saving || projects.length === 0} onchange={(event) => {
					if (event.currentTarget instanceof HTMLSelectElement) requested = { scope, id: event.currentTarget.value };
				}}>
					{#if projects.length === 0}<option value="">{t('create.noProjects')}</option>{/if}
					{#each projects as project (project.id)}<option value={project.id}>{project.name}</option>{/each}
				</SelectInput>
			</Field>
			{#if authorized && $auth.token && projectId && catalogs}
				{#key JSON.stringify([scope, projectId, management])}
					<GpuResidentCreateForm {projectId} {management} {managementAccount} {residents} {loading} {vpnAvailable} {vpnOnlyAvailable} labelledBy={`${id}-create`} {onchanged} bind:saving oncatalog={(catalog) => catalogs?.set(projectId, catalog)} />
				{/key}
			{/if}
		</div>
	</section>
	{#if authorized && residents.length && $auth.token && $auth.projectId}{#key scope}<ResidentPackages token={$auth.token} projectId={$auth.projectId} />{/key}{/if}
{/if}

{#snippet copyValue(field: 'account' | 'publicKey', label: string, action: string, value: string)}
	<div class="min-w-0">
		<dt class="text-sm font-medium text-ink-0">{label}</dt>
		<dd class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<code class="min-w-0 break-all text-sm text-ink-2">{value}</code>
			<Button type="button" variant="secondary" size="sm" onclick={() => copy(field, value)}>{action}</Button>
		</dd>
		<p role="status" class="text-sm text-ink-2">
			{#if copyFeedback?.scope === scope && copyFeedback.field === field}
				{copyFeedback.copied ? t('management.copied') : t('management.copyFailed')}
			{/if}
		</p>
	</div>
{/snippet}
