<script lang="ts">
	import { t } from '$lib/i18n/ns/admin-storage';
	import { createAdminVolumeDetailController, provideAdminVolumeDetailController } from '$lib/stores/adminVolumeDetailController.svelte';
	import AdminVolumeDetailHeader from '$lib/components/admin-volume/AdminVolumeDetailHeader.svelte';
	import AdminVolumeStatusBar from '$lib/components/admin-volume/AdminVolumeStatusBar.svelte';
	import AdminVolumeDeleteDiagnosticSection from '$lib/components/admin-volume/AdminVolumeDeleteDiagnosticSection.svelte';
	import AdminVolumeBasicInfoSection from '$lib/components/admin-volume/AdminVolumeBasicInfoSection.svelte';
	import AdminVolumePropertiesSection from '$lib/components/admin-volume/AdminVolumePropertiesSection.svelte';
	import AdminVolumeAttachmentsSection from '$lib/components/admin-volume/AdminVolumeAttachmentsSection.svelte';
	import AdminVolumeMetadataSection from '$lib/components/admin-volume/AdminVolumeMetadataSection.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import AdminVolumeTransferModal from '$lib/components/admin/volumes/AdminVolumeTransferModal.svelte';
	import type { AdminVolumeDetail } from '$lib/types/volume';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { provideTableViewVisibility } from '$lib/utils/tableView.svelte';
	let transferVolume = $state<Pick<AdminVolumeDetail, 'id' | 'name' | 'status'> | null>(null);

	interface Props {
		volumeId: string;
		onClose?: () => void;
		onRefresh?: () => void;
		token?: string;
		projectId?: string;
		fastRefreshEnabled?: boolean;
	}

	let { volumeId, onClose, onRefresh, token, projectId, fastRefreshEnabled = false }: Props = $props();
	const tableOwner = $derived(JSON.stringify([volumeId, projectId, $auth.sessionId, $auth.userId, $auth.identityDomainId, $auth.domainId, $auth.projectId, $auth.isSystemAdmin, !!$auth.token, !!token]));

	const s = createAdminVolumeDetailController({
		volumeId: () => volumeId,
		token: () => token,
		projectId: () => projectId,
		owner: () => $authDisplayContext.key,
		fastRefreshEnabled: () => fastRefreshEnabled && $authDisplayContext.ready,
		onClose: () => onClose?.(),
		onRefresh: () => onRefresh?.(),
	});
	provideAdminVolumeDetailController(s);
	provideTableViewVisibility(() => !!s.volume && !s.error);
</script>

<div class="flex flex-col h-full">
	<AdminVolumeDetailHeader {onClose} />

	<div class="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto {s.loading && !s.volume ? '' : 'p-4 sm:p-5 space-y-4'}">
		{#if s.loading && !s.volume}
			<LoadingState variant="surface" label={t('volumeDetail.loading')} />
		{:else}
			{#if s.error}<div class="text-red-400 text-sm">{s.error}</div>{/if}
			<div class="motion-stagger space-y-4">
				{#if s.volume && !s.error}
					<AdminVolumeStatusBar />
					{#if (s.volume.status === 'available' && s.volume.attachments.length === 0) || s.volume.status === 'awaiting-transfer'}
						<Button variant="outline" onclick={() => { transferVolume = { id: s.volume!.id, name: s.volume!.name, status: s.volume!.status }; }}>{t('volumeList.action.transfer')}</Button>
					{/if}
				{/if}
				{#if s.recoveryResult || (s.volume && !s.error && (s.canDiagnose || s.deleteDiagnostic || s.diagnosticLoading || s.diagnosticError))}
					<AdminVolumeDeleteDiagnosticSection />
				{/if}
				{#if s.volume && !s.error}
					<AdminVolumeBasicInfoSection />
					<AdminVolumePropertiesSection />
				{/if}
			</div>
		{/if}
		{#key tableOwner}
			<div hidden={!s.volume || !!s.error} class="space-y-4">
				<AdminVolumeAttachmentsSection />
				<AdminVolumeMetadataSection />
			</div>
		{/key}
	</div>
</div>

{#if transferVolume}
	{#key transferVolume.id}
		<AdminVolumeTransferModal volume={transferVolume} onClose={() => { transferVolume = null; }} onSuccess={() => { void s.fetchVolume(); onRefresh?.(); }} />
	{/key}
{/if}
