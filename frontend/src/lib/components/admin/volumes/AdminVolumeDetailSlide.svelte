<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import { t } from '$lib/i18n/ns/admin-storage';

	let {
		volumeId,
		token,
		projectId,
		fastRefreshEnabled = false,
		onClose,
		onRefresh,
	}: {
		volumeId: string;
		token?: string;
		projectId?: string;
		fastRefreshEnabled?: boolean;
		onClose: () => void;
		onRefresh: () => void;
	} = $props();
</script>

<SlidePanel {onClose} ariaLabel={t('volumeDetail.ariaLabel')} width="w-full md:w-[50vw] max-w-2xl" dataTour="admin-storage-detail">
	{#await import('$lib/components/AdminVolumeDetailPanel.svelte')}
		<div class="flex min-h-full flex-col"><LoadingState variant="surface" label={t('volumeDetail.loading')} /></div>
	{:then { default: Panel }}
		<Panel {volumeId} {onClose} {onRefresh} {token} {projectId} {fastRefreshEnabled} />
	{:catch}
		<div class="p-6">
			<a href="/admin/volumes/{volumeId}" class="text-warm-text hover:text-warm-text-hover">{t('volumeDetail.openPage')}</a>
		</div>
	{/await}
</SlidePanel>
