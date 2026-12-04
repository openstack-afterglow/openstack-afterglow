<script lang="ts">
	import { untrack } from 'svelte';
	import { t } from '$lib/i18n/ns/containers-shell';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createContainerDetailController, provideContainerDetailController } from '$lib/stores/containerDetailController.svelte';
	import ContainerDetailHeader from '$lib/components/container/ContainerDetailHeader.svelte';
	import ContainerActionsBar from '$lib/components/container/ContainerActionsBar.svelte';
	import ContainerBasicInfoSection from '$lib/components/container/ContainerBasicInfoSection.svelte';
	import ContainerNetworkSection from '$lib/components/container/ContainerNetworkSection.svelte';
	import ContainerLogsSection from '$lib/components/container/ContainerLogsSection.svelte';

	interface Props {
		containerId: string;
		onClose?: () => void;
		adminMode?: boolean;
		onRefresh?: () => void;
	}

	let { containerId, onClose, adminMode = false, onRefresh }: Props = $props();

	const owner = $derived(JSON.stringify([$authDisplayContext.key, adminMode ? $adminInventoryScope.revision : null]));

	const s = createContainerDetailController({
		containerId: () => containerId,
		adminMode: () => adminMode,
		token: () => $auth.token ?? undefined,
		projectId: () => $auth.projectId ?? undefined,
		owner: () => owner,
		onClose: () => onClose?.(),
		onRefresh: () => onRefresh?.(),
	});
	provideContainerDetailController(s);

	const ar = createAutoRefresh((force) => s.fetchContainer(force), {
		storageKey: 'container-detail-panel',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 10,
		intervalOptions: [10, 15, 30, 60],
	});
	s.watchStatus(() => ar.active);

	$effect(() => {
		void owner;
		void adminMode;
		void $auth.token;
		if (containerId) untrack(() => { void s.fetchContainer(); });
	});
</script>

<div class="flex flex-col h-full">
	<ContainerDetailHeader {ar} {onClose} {containerId} />

	<div class="flex min-h-0 flex-1 flex-col overflow-y-auto {s.loading && s.container?.uuid !== containerId ? '' : 'p-5 space-y-4'}">
		{#if s.loading && s.container?.uuid !== containerId}
			<LoadingState variant="surface" label={t('container.loading')} />
		{:else if s.error}
			<div class="text-red-400 text-sm">{s.error}</div>
		{:else if s.container}
			<ContainerActionsBar />
			<ContainerBasicInfoSection />
			<ContainerNetworkSection />
			<ContainerLogsSection />
		{:else}
			<p role="status" class="text-ink-2 text-sm">{t('instances.empty.title')}</p>
		{/if}
	</div>
</div>
