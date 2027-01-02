<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/drover';
	import { t as tc } from '$lib/i18n/ns/common';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { k3sPermissions } from '$lib/stores/k3sPermissions';
	import K3sClusterHeader from './K3sClusterHeader.svelte';
	import K3sDeleteProgress from './K3sDeleteProgress.svelte';
	import K3sClusterInfoCard from './K3sClusterInfoCard.svelte';
	import K3sClusterNodesCard from './K3sClusterNodesCard.svelte';
	import K3sClusterVmList from './K3sClusterVmList.svelte';
	import K3sNodegroupsSection from './K3sNodegroupsSection.svelte';
	import K3sClusterNetworksCard from './K3sClusterNetworksCard.svelte';
	import K3sClusterGrid from './K3sClusterGrid.svelte';
	import { useK3sClusterDetailController } from '$lib/stores/k3sClusterDetailController.svelte';
	import K3sClusterAuthorizationNotice from './K3sClusterAuthorizationNotice.svelte';

	const s = useK3sClusterDetailController();

	const isStampede = $derived(s.cluster?.stampede_enabled === true);
	const canEnableStampede = $derived(!isStampede && s.cluster?.status === 'ACTIVE');

	let disabling = $state(false);
	let enabling = $state(false);
	let stampedeError = $state('');

	// Drover refuses Stampede for clusters without current resource authority (409); show why.
	function stampedeFailure(error: unknown): string {
		return t('overview.main.stampedeFailed', {
			detail: error instanceof ApiError ? error.message : t('detail.serverError'),
		});
	}

	async function disableStampede() {
		if (!$k3sPermissions.editClusters || !s.cluster?.id || disabling) return;
		disabling = true;
		stampedeError = '';
		const token = $auth.token ?? undefined;
		const projectId = s.projectId;
		try {
			await api.post(`/api/v1/k3s/clusters/${s.cluster.id}/stampede/disable`, {}, token, projectId);
		} catch (error) {
			stampedeError = stampedeFailure(error);
		} finally {
			disabling = false;
		}
	}

	async function enableStampede() {
		if (!$k3sPermissions.editClusters || !s.cluster?.id || enabling) return;
		enabling = true;
		stampedeError = '';
		const token = $auth.token ?? undefined;
		const projectId = s.projectId;
		try {
			await api.post(`/api/v1/k3s/clusters/${s.cluster.id}/stampede/enable`, {}, token, projectId);
		} catch (error) {
			stampedeError = stampedeFailure(error);
		} finally {
			enabling = false;
		}
	}
	let { applications }: { applications?: Snippet } = $props();
</script>

<K3sClusterHeader />
{#if s.deleteProgress}<K3sDeleteProgress />{/if}
<K3sClusterAuthorizationNotice />
{@render applications?.()}

{#if isStampede}
	<div class="mb-3 flex min-w-0 flex-wrap items-center justify-between gap-2 bg-surface-selected/20 border border-action-warm/40 rounded-lg px-3 py-2.5">
		<div class="flex min-w-0 flex-wrap items-center gap-2">
			<span class="text-warm-text text-sm font-medium">{t('overview.main.stampedeMode')}</span>
			<span class="text-xs text-warm-text">{t('overview.main.stampedeDescription')}</span>
		</div>
		<button
			onclick={disableStampede}
			disabled={!$k3sPermissions.editClusters || disabling}
			class="text-xs text-warm-text hover:text-red-400 disabled:opacity-50 transition-colors px-2 py-1 rounded"
		>{#if disabling}<LoadingState variant="control" label={tc('state.processing')} />{:else}{t('overview.main.disable')}{/if}</button>
	</div>
{:else if canEnableStampede}
	<div class="mb-3 flex min-w-0 flex-wrap items-center justify-between gap-2 bg-surface-sunken/50 border border-line-2 rounded-lg px-3 py-2.5">
		<div class="flex min-w-0 flex-wrap items-center gap-2">
			<span class="text-ink-2 text-sm">{t('overview.main.stampedeAutoscale')}</span>
			<span class="text-xs text-ink-2">{t('overview.main.enableHint')}</span>
		</div>
		<button
			onclick={enableStampede}
			disabled={!$k3sPermissions.editClusters || enabling}
			class="text-xs text-ink-2 hover:text-warm-text-hover disabled:opacity-50 transition-colors px-2 py-1 rounded border border-line-2 hover:border-action-warm"
		>{#if enabling}<LoadingState variant="control" label={tc('state.processing')} />{:else}{t('overview.main.enable')}{/if}</button>
	</div>
{/if}
{#if stampedeError}
	<Alert tone="danger" class="mb-3">{stampedeError}</Alert>
{/if}

<div class="grid grid-cols-1 @3xl/panel:grid-cols-2 gap-3 mb-4">
	<K3sClusterInfoCard />
	<K3sClusterNodesCard />
</div>
{#if s.cluster}
	{#key s.cluster.id}
		<K3sClusterGrid>
			{#snippet list()}
				<K3sClusterVmList />
				<K3sClusterNetworksCard />
			{/snippet}
		</K3sClusterGrid>
	{/key}
{/if}
<div class="mt-3"><K3sNodegroupsSection /></div>
