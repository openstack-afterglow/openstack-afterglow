<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Field, FormModal, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import type { RemovalPreview } from '$lib/types/residentProtection';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';

	/** Removes a managed instance. The boot disk is kept unless its deletion is chosen and confirmed here. */
	let { resident = $bindable(null), projects, onchanged }: {
		resident?: ResidentInstance | null;
		projects: readonly { id: string; name: string }[];
		onchanged: () => void | Promise<void>;
	} = $props();
	const id = $props.id();
	const scope = $derived(sessionScopeKey($auth));
	const path = $derived(resident ? `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(resident.resident_id)}` : '');
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const projectName = (projectId: string) => projects.find(project => project.id === projectId)?.name ?? projectId;

	let preview = $state.raw<RemovalPreview | null>(null);
	let previewFailed = $state(false);
	let deleteDisk = $state(false);
	let name = $state('');
	let sending = $state(false);
	let error = $state('');
	let done = $state<{ scope: string; name: string; projectId: string; disk: { id: string; name: string } | null; deletes: boolean; sent: boolean } | null>(null);
	let read = 0;

	const disk = $derived(preview?.boot_volume ?? null);
	const valid = $derived(Boolean(resident && name === resident.name && (preview || previewFailed)
		&& (!deleteDisk || (preview?.can_delete_disk && disk))));

	$effect(() => {
		void path;
		void scope;
		deleteDisk = false;
		name = '';
		error = '';
		sending = false;
		untrack(() => void load());
		return () => { read += 1; };
	});

	async function load(): Promise<void> {
		const mine = ++read;
		preview = null;
		previewFailed = false;
		const { token, projectId } = $auth;
		if (!path || !token || !projectId) return;
		try {
			const next = await api.get<RemovalPreview>(`${path}/removal`, token, projectId, { refresh: true });
			if (mine === read) preview = next;
		} catch {
			if (mine === read) previewFailed = true;
		}
	}

	async function remove(): Promise<void> {
		const { token, projectId } = $auth;
		if (!valid || !resident || !token || !projectId || sending) return;
		const target = resident;
		const seen = preview;
		const owner = scope;
		// Only what was shown and agreed to can be deleted; without a body the disk is kept.
		const body = deleteDisk && seen?.boot_volume ? {
			delete_boot_disk: true, confirmation: name,
			boot_volume_id: seen.boot_volume.id, snapshot_ids: seen.snapshots.map(row => row.id),
		} : { delete_boot_disk: false };
		sending = true;
		error = '';
		try {
			const result = await api.delete<ResidentInstance>(path, token, projectId, { jsonBody: body });
			if (scope !== owner) return;
			const deletes = Boolean(result.removal?.delete_boot_disk);
			done = {
				scope: owner, name: target.name, projectId: seen?.project_id ?? target.project_id ?? projectId, deletes,
				sent: deletes && !body.delete_boot_disk,
				disk: seen?.boot_volume && seen.kept_name ? { id: seen.boot_volume.id, name: seen.kept_name } : null,
			};
			resident = null;
			await onchanged();
		} catch (caught) {
			if (scope !== owner || resident !== target) return;
			error = reservationErrorText(caught, tr('error.generic'));
			// The disk or its snapshots may have changed: show them again and ask again.
			deleteDisk = false;
			name = '';
			await load();
		} finally {
			if (scope === owner) sending = false;
		}
	}
</script>

{#if done?.scope === scope}
	<Alert tone={done.sent ? 'warning' : 'success'}>
		{#if done.deletes}
			<p>{t('removal.startedDelete', { name: done.name })}</p>
			{#if done.sent}<p class="mt-1">{t('removal.alreadySent')}</p>{/if}
		{:else if done.disk}
			<p class="break-words">{t('removal.startedKeep', { name: done.name, disk: done.disk.name })}</p>
			{#if done.projectId !== $auth.projectId}<p class="mt-1">{t('removal.otherProject', { project: projectName(done.projectId) })}</p>{/if}
		{:else}
			<p>{t('removal.startedUnknown', { name: done.name })}</p>
		{/if}
		{#snippet actions()}
			{#if done && !done.deletes && done.projectId === $auth.projectId}
				<Button size="sm" variant="secondary" href={done.disk ? `/dashboard/volumes/${encodeURIComponent(done.disk.id)}` : '/dashboard/volumes'}>{done.disk ? t('removal.openDisk') : t('removal.openVolumes')}</Button>
			{/if}
			<Button size="sm" variant="secondary" onclick={() => { done = null; }}>{tc('actions.close')}</Button>
		{/snippet}
	</Alert>
{/if}

{#if resident}
	<FormModal open title={t('removal.title', { name: resident.name })} submitting={sending} onClose={() => { resident = null; }}>
		<div class="space-y-4">
			<p class="text-sm text-ink-1">{t('removal.server')}</p>
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if previewFailed}
				<Alert tone="warning">
					{t('removal.loadFailed')}
					{#snippet actions()}<Button size="sm" variant="secondary" disabled={sending} onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
				</Alert>
			{:else if !preview}
				<LoadingState variant="section" />
			{:else if disk}
				{@const size = number.format(disk.size_gb)}
				{#if !deleteDisk}
					<div class="space-y-1 text-sm text-ink-1">
						<p class="break-words">{t('removal.kept', { disk: disk.name || disk.id, size, project: projectName(preview.project_id) })}</p>
						{#if preview.kept_name}<p class="break-words">{t('removal.keptName', { name: preview.kept_name })}</p>{/if}
						<p>{t('removal.schedule', { snapshots: preview.snapshots.length, backups: preview.backups.length })}</p>
					</div>
				{/if}
				{#if preview.can_delete_disk}
					<label class="flex min-h-11 items-center gap-2 text-sm text-ink-0">
						<input type="checkbox" class="shrink-0 accent-accent" bind:checked={deleteDisk} disabled={sending} onchange={() => { name = ''; }} />
						{t('removal.deleteOption')}
					</label>
				{/if}
				{#if deleteDisk}
					<Alert tone="danger">
						<p class="break-words">{t('removal.deleteWarning', { disk: disk.name || disk.id, size })}</p>
						{#if preview.snapshots.length}
							<p class="mt-2">{t('removal.deleteSnapshots', { count: preview.snapshots.length })}</p>
							<ul class="mt-1 max-h-40 list-disc overflow-y-auto ps-5">
								{#each preview.snapshots as row (row.id)}
									<li class="break-words">{row.name || row.id}{#if row.created_at}{' · '}<time datetime={row.created_at}>{date.format(new Date(row.created_at))}</time>{/if}</li>
								{/each}
							</ul>
						{/if}
						<p class="mt-2">{preview.backups.length ? t('removal.backupsKept', { count: preview.backups.length }) : t('removal.noBackups')}</p>
					</Alert>
				{/if}
			{:else}
				<Alert tone="warning">{t('removal.unknownDisk')}</Alert>
			{/if}
			<Field label={t('removal.confirmName', { name: resident.name })} for={`${id}-name`} required>
				<TextInput id={`${id}-name`} bind:value={name} maxlength={255} autocomplete="off" disabled={sending} />
			</Field>
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { resident = null; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!valid || sending} onclick={() => void remove()}>{deleteDisk ? t('removal.submitDelete') : t('removal.submitKeep')}</Button>
		{/snippet}
	</FormModal>
{/if}
