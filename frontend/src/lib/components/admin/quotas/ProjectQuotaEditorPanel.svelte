<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { auth } from '$lib/stores/auth';
	import { createAdminQuotasController } from '$lib/stores/adminQuotasController.svelte';
	import ProjectQuotaForm from '$lib/components/admin/quotas/ProjectQuotaForm.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';

	/** Mount with `{#key projectId}`: one controller never serves two projects. */
	let { projectId }: { projectId: string } = $props();
	const ctrl = createAdminQuotasController({
		token: () => get(auth).token ?? undefined,
		projectId: () => get(auth).projectId ?? undefined,
		userId: () => get(auth).userId ?? undefined,
	});
	onMount(() => { ctrl.selectedProjectId = untrack(() => projectId); void ctrl.loadQuotas(); });
</script>

<p class="mb-4 max-w-3xl text-sm text-ink-2">{t('quotaPage.projectEditHelp')}</p>
{#if ctrl.quotaLoading}
	<LoadingState variant="section" />
{:else if ctrl.quotas}
	<ProjectQuotaForm
		quotas={ctrl.quotas}
		{projectId}
		saving={ctrl.saving}
		savingSection={ctrl.savingSection}
		sectionErrors={ctrl.sectionErrors}
		sectionSuccesses={ctrl.sectionSuccesses}
		onSaveSection={ctrl.saveSectionQuotas}
	/>
{:else}
	<Alert tone="danger">{t('quotaPage.unavailable')}</Alert>
{/if}
