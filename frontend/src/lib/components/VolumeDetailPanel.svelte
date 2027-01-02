<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/volume';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { createVolumeDetailController, provideVolumeDetailController } from '$lib/stores/volumeDetailController.svelte';
	import type { Volume } from '$lib/types/volume';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import VolumeDetailHeader from '$lib/components/volume/VolumeDetailHeader.svelte';
	import VolumeInfoCard from '$lib/components/volume/VolumeInfoCard.svelte';
	import VolumeAttachmentsList from '$lib/components/volume/VolumeAttachmentsList.svelte';
	import VolumeSnapshotsSection from '$lib/components/volume/VolumeSnapshotsSection.svelte';
	import VolumeActions from '$lib/components/volume/VolumeActions.svelte';
	import VolumeAttachModal from '$lib/components/volume/VolumeAttachModal.svelte';
	import VolumesModalStack from '$lib/components/volume/VolumesModalStack.svelte';
	import { betaFeatures } from '$lib/stores/betaFeatures';

	interface Props {
		volumeId: string;
		onClose?: () => void;
		onDeleted?: () => void;
		onRenamed?: (volume: Volume) => void;
		onChanged?: () => void;
		/** Bump to reload after the volume was mutated outside this panel (e.g. list rename). */
		refreshKey?: number;
	}

	let { volumeId, onClose, onDeleted, onRenamed, onChanged, refreshKey = 0 }: Props = $props();
	let extendTarget = $state<Volume | null>(null);
	let cloneTarget = $state<Volume | null>(null);
	let backupTarget = $state<Volume | null>(null);
	let snapshotTarget = $state<Volume | null>(null);
	let transferTarget = $state<Volume | null>(null);
	const panelOwner = $derived(JSON.stringify([sessionScopeKey($auth), $authDisplayContext.ready]));

	function refreshAfterAction() {
		void s.loadAll();
		onChanged?.();
	}

	function finishTransfer() {
		transferTarget = null;
		refreshAfterAction();
	}

	const s = createVolumeDetailController({
		volumeId: () => volumeId,
		token: () => $auth.token ?? undefined,
		projectId: () => $auth.projectId ?? undefined,
		owner: () => panelOwner,
		fastOwner: () => $authDisplayContext.key,
		fastRefreshEnabled: () => ar.active && $authDisplayContext.ready,
		refreshKey: () => refreshKey,
		onDeleted: () => onDeleted?.(),
		onClose: () => onClose?.(),
		onRenamed: (volume) => onRenamed?.(volume),
		onChanged: () => onChanged?.(),
		isSystemAdmin: () => !!$auth.isSystemAdmin,
		volumeSnapshotsEnabled: () => $betaFeatures.volumeSnapshots,
	});
	provideVolumeDetailController(s);

	const ar = createAutoRefresh((force) => s.loadAll(force), {
		storageKey: 'volume-detail-panel',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 15,
		intervalOptions: [10, 15, 30, 60],
	});

	// Keep the panel open for permission updates and token rotation within the same login.
	let loadedScope = '';
	$effect(() => {
		const id = volumeId;
		const ready = $authDisplayContext.ready;
		const scope = JSON.stringify([id, panelOwner]);
		if (scope === loadedScope) return;
		loadedScope = scope;
		untrack(() => {
			extendTarget = null;
			cloneTarget = null;
			backupTarget = null;
			snapshotTarget = null;
			transferTarget = null;
			s.reset();
			if (id && ready) void s.loadAll();
		});
	});

	let appliedRefreshKey = untrack(() => refreshKey);
	$effect(() => {
		const key = refreshKey;
		if (key === appliedRefreshKey) return;
		appliedRefreshKey = key;
		untrack(() => void s.loadAll());
	});
</script>

<div class="flex min-h-full flex-col {onClose ? 'p-4 @md/panel:p-6' : ''}">
	<!-- SlidePanel 안(onClose 전달)에서는 닫기를 SlidePanel 이 그린다. 단독 라우트에서만 목록 백링크를 둔다. -->
	{#if !onClose}
		<a href="/dashboard/volumes" class="mb-4 inline-block text-ink-2 hover:text-ink-1 text-sm transition-colors">{t('detailPanel.backToList')}</a>
	{/if}
	<VolumeDetailHeader {ar} />

	{#if s.loading && !s.volume}
		<div class="rounded-lg border border-line p-4"><LoadingState variant="section" label={t('detailPanel.loading')} /></div>
	{:else}
		{#if s.error}
			<div class="text-red-400 text-sm bg-red-900/20 border border-red-800 rounded-lg px-4 py-3 mb-4">{s.error}</div>
		{/if}
		{#if s.volume}
			<div class="motion-stagger">
				<VolumeInfoCard />
				<VolumeAttachmentsList />
				{#if $betaFeatures.volumeSnapshots}<VolumeSnapshotsSection />{/if}
				<VolumeActions
					onExtend={(vol) => extendTarget = vol}
					onClone={(vol) => cloneTarget = vol}
					onBackup={(vol) => backupTarget = vol}
					onSnapshot={(vol) => snapshotTarget = vol}
					onTransfer={(vol) => transferTarget = vol}
				/>
			</div>
		{/if}
	{/if}
</div>

{#if s.showAttachModal}
	<VolumeAttachModal />
{/if}

<VolumesModalStack
	transferVolumeId={transferTarget?.id ?? ''}
	transferVolumeName={transferTarget?.name ?? ''}
	showTransfer={!!transferTarget}
	{extendTarget}
	{cloneTarget}
	projectId={$auth.projectId ?? undefined}
	{backupTarget}
	{snapshotTarget}
	renameTarget={s.showRenameModal ? s.volume : null}
	volumeSnapshotsEnabled={$betaFeatures.volumeSnapshots}
	onCloseTransfer={() => transferTarget = null}
	onTransferChanged={refreshAfterAction}
	onTransferred={finishTransfer}
	onCloseExtend={() => extendTarget = null}
	onExtendSuccess={() => { extendTarget = null; refreshAfterAction(); }}
	onCloseClone={() => cloneTarget = null}
	onCloned={() => { cloneTarget = null; onChanged?.(); }}
	onCloseBackup={() => backupTarget = null}
	onBackupSuccess={() => { backupTarget = null; refreshAfterAction(); }}
	onCloseSnapshot={() => snapshotTarget = null}
	onSnapshotSuccess={() => { snapshotTarget = null; refreshAfterAction(); }}
	onCloseRename={() => s.closeRenameModal()}
	onRenamed={(updated) => s.applyRenamedVolume(updated)}
/>
