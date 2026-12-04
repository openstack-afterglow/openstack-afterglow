<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/admin-storage';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { page } from '$app/stores';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ApiError } from '$lib/api/client';
	import { projectNames } from '$lib/stores/projectNames';
	import type { AdminVolumeDetail } from '$lib/types/volume';
	import AdminVolumeDetailHeader from '$lib/components/admin/volumes/id/AdminVolumeDetailHeader.svelte';
	import AdminVolumeInfoCards from '$lib/components/admin/volumes/id/AdminVolumeInfoCards.svelte';
	import AdminVolumeAttachmentTable from '$lib/components/admin/volumes/id/AdminVolumeAttachmentTable.svelte';
	import AdminVolumeMetadataCard from '$lib/components/admin/volumes/id/AdminVolumeMetadataCard.svelte';
	import AdminVolumeExtendModal from '$lib/components/admin/volumes/id/AdminVolumeExtendModal.svelte';
	import AdminVolumeResetStatusModal from '$lib/components/admin/volumes/id/AdminVolumeResetStatusModal.svelte';
	import { toast } from '$lib/stores/toast';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import AdminVolumeDetailSlide from '$lib/components/admin/volumes/AdminVolumeDetailSlide.svelte';
	import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
	import { ADMIN_VOLUME_REFRESH_KEY, isVolumeTransition, readVolumeForRefresh } from '$lib/utils/volumeRefresh';

	const volumeId = $derived($page.params.id);
	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	let volume = $state<AdminVolumeDetail | null>(null);
	let loading = $state(true);
	let error = $state('');
	let deleting = $state(false);
	let showReset = $state(false);
	let resetting = $state(false);
	let showExtend = $state(false);
	let extending = $state(false);
	let showDiagnostic = $state(false);
	let generation = $state(0);
	let volumeReadPending = $state(false);
	let observedScope = $state('');
	let fastRefreshEnabled = $state(false);
	const owner = $derived(JSON.stringify([volumeId, $authDisplayContext.key]));

	$effect(() => {
		const key = `autoRefresh.${ADMIN_VOLUME_REFRESH_KEY}.active`;
		const readPreference = () => { fastRefreshEnabled = localStorage.getItem(key) !== 'false'; };
		function onStorage(event: StorageEvent) {
			if (event.key === key || event.key === null) readPreference();
		}
		readPreference();
		window.addEventListener('storage', onStorage);
		return () => window.removeEventListener('storage', onStorage);
	});

	createTargetedRefresh({
		enabled: () => fastRefreshEnabled && $authDisplayContext.ready && observedScope === owner
			&& !showDiagnostic && !volumeReadPending && !deleting && !extending && !resetting,
		scope: () => JSON.stringify([owner, generation]),
		targets: () => volume && volume.id === volumeId && isVolumeTransition(volume.status) ? [volume.id] : [],
		read: (id, signal) => readVolumeForRefresh(id, token, projectId, signal, true),
		apply: (id, result) => {
			if (result === null) {
				volume = null;
				error = t('volumeDetail.lookupFailed', { status: 404 });
			} else if (result.id === id) {
				volume = { ...volume!, ...result };
				error = '';
			}
		},
	});

	async function fetchVolume() {
		if (!volumeId || !$authDisplayContext.ready) return;
		const scope = owner;
		const gen = ++generation;
		volumeReadPending = true;
		try {
			const result = await api.get<AdminVolumeDetail>(`/api/v1/admin/volumes/${volumeId}`, token, projectId);
			if (scope !== owner || gen !== generation) return;
			observedScope = scope;
			volume = result;
			error = '';
		} catch (e) {
			if (scope !== owner || gen !== generation) return;
			error = e instanceof ApiError ? t('volumeDetail.lookupFailed', { status: e.status }) : t('volumeDetail.serverError');
		} finally {
			if (gen === generation) {
				volumeReadPending = false;
				loading = false;
			}
		}
	}

	async function deleteVolume() {
		if (!volume || !await confirmDialog(t('volumeDetail.deleteConfirm', { name: volume.name || volume.id }))) return;
		deleting = true;
		try {
			await api.delete(`/api/v1/admin/volumes/${volumeId}`, token, projectId);
			goto('/admin/volumes');
		} catch (e) {
			toast.error(t('volumeDetail.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
			deleting = false;
		}
	}

	async function resetVolumeStatus(status: string): Promise<boolean> {
		resetting = true;
		try {
			await api.post(`/api/v1/admin/volumes/${volumeId}/reset-status`, { status }, token, projectId);
			showReset = false;
			await fetchVolume();
			return true;
		} catch (e) {
			toast.error(t('volumeDetail.resetFailed', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			resetting = false;
		}
	}

	async function extendVolume(newSize: number): Promise<boolean> {
		if (!volume || newSize <= volume.size) {
			toast.warning(t('volumeDetail.sizeValidation'));
			return false;
		}
		extending = true;
		try {
			await api.post(`/api/v1/admin/volumes/${volumeId}/extend`, { new_size: newSize }, token, projectId);
			showExtend = false;
			await fetchVolume();
			return true;
		} catch (e) {
			toast.error(t('volumeDetail.extendFailed', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			extending = false;
		}
	}

	$effect(() => {
		owner;
		const ready = $authDisplayContext.ready;
		loading = true;
		volume = null;
		error = '';
		showDiagnostic = false;
		if (ready) untrack(() => { void fetchVolume(); projectNames.load(token, projectId); });
	});
</script>

<PageShell>
	<div class="flex items-center gap-3 mb-6">
		<a href="/admin/volumes" class="text-ink-2 hover:text-ink-0 text-sm transition-colors">{t('volumeDetail.back')}</a>
	</div>
	{#if loading}
		<LoadingState variant="surface" label={t('volumeDetail.loadingInfo')} />
	{:else if error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>
	{:else if volume}
		<AdminVolumeDetailHeader {volume} {deleting} onExtend={() => { showExtend = true; }} onResetStatus={() => { showReset = true; }} onDelete={deleteVolume} />
		{#if /^(error|deleting|creating|downloading)/i.test(volume.status)}
			<div class="my-4 space-y-2">
				{#if volume.status === 'creating' || volume.status === 'downloading'}<Alert tone="info">{t('volumeDelete.creationHelp')}</Alert>{/if}
				<Button variant="outline" onclick={() => { showDiagnostic = true; }}>{t('volumeDelete.openDiagnostic')}</Button>
			</div>
		{/if}
		<AdminVolumeInfoCards {volume} />
		<AdminVolumeAttachmentTable attachments={volume.attachments} />
		<AdminVolumeMetadataCard metadata={volume.metadata} />
	{/if}
</PageShell>

<AdminVolumeExtendModal bind:open={showExtend} currentSize={volume?.size ?? 0} {extending} onExtend={extendVolume} />
<AdminVolumeResetStatusModal bind:open={showReset} {resetting} onReset={resetVolumeStatus} />
{#if showDiagnostic && volumeId}
	<AdminVolumeDetailSlide {volumeId} {token} {projectId} {fastRefreshEnabled} onClose={() => { showDiagnostic = false; }} onRefresh={() => { void fetchVolume(); }} />
{/if}
