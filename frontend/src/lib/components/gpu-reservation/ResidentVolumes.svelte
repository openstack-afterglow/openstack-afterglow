<script lang="ts">
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, ConfirmTextField, Field, FormModal, Pill, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	interface Volume {
		id: string;
		name: string;
		size_gb: number;
		target_size_gb: number | null;
		is_owner: boolean;
		access_user: string;
		mount_path: string;
		/** The link in the user's home, or null when that name is taken there. */
		home_path?: string | null;
		operation: 'create' | 'extend' | 'remove';
		step: string;
		status: 'working' | 'ready' | 'error';
		last_error_code: string | null;
		revision: number;
	}
	type Action = 'add' | 'extend' | 'remove';
	let { residentId, token, projectId }: { residentId: string; token: string; projectId: string } = $props();
	const id = $props.id();
	let volumes = $state<Volume[]>([]);
	let canWrite = $state(false);
	let loading = $state(true);
	let loadError = $state(false);
	let feedback = $state('');
	let copied = $state('');
	let dialog = $state<{ action: Action; volume?: Volume } | null>(null);
	let open = $state(false);
	let name = $state('');
	let size = $state('');
	let sending = $state(false);
	let dialogError = $state('');
	let number = $derived(new Intl.NumberFormat(intlLocale()));
	let validSize = $derived(/^\d+$/.test(size) && Number(size) <= 2_147_483_647 && Number(size) > (dialog?.volume?.size_gb ?? 0));
	let valid = $derived(dialog?.action === 'remove' ? name === dialog.volume?.name
		: validSize && (dialog?.action === 'extend' || /^[a-z0-9][a-z0-9_-]{0,47}$/.test(name)));

	interface Scope { controller: AbortController; path: string; token: string; projectId: string;
		timer?: ReturnType<typeof setTimeout>; read: number }
	let active: Scope | undefined;

	$effect(() => {
		const scope: Scope = { controller: new AbortController(), token, projectId, read: 0,
			path: `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/volumes` };
		active = scope;
		volumes = [];
		canWrite = false;
		loading = true;
		loadError = false;
		open = false;
		dialog = null;
		sending = false;
		feedback = '';
		copied = '';
		void refresh(scope);
		return () => { scope.controller.abort(); clearTimeout(scope.timer); };
	});

	async function refresh(scope = active) {
		if (!scope || scope.controller.signal.aborted) return;
		clearTimeout(scope.timer);
		const read = ++scope.read;
		try {
			const data = await api.get<{ volumes: Volume[]; can_write: boolean }>(scope.path, scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (scope.controller.signal.aborted || read !== scope.read) return;
			volumes = data.volumes;
			canWrite = data.can_write;
			loadError = false;
		} catch {
			if (scope.controller.signal.aborted || read !== scope.read) return;
			loadError = true;
		} finally {
			if (!scope.controller.signal.aborted && read === scope.read) {
				loading = false;
				// Slow refresh also notices the start/end of a booking without navigating away.
				scope.timer = setTimeout(() => { void refresh(scope); }, volumes.some(row => row.status === 'working') ? 4000 : 30000);
			}
		}
	}

	function errorText(code: string | null) {
		switch (code) {
			case 'gpu_resident_resize_in_progress': return t('resize.inProgress');
			case 'gpu_resident_volume_home_blocked': return t('volumes.homeBlocked');
			case 'gpu_resident_volume_busy': return t('volumes.busy');
			case 'gpu_resident_volume_quota': return t('volumes.quota');
			case 'gpu_resident_volume_quota_unavailable': return t('volumes.quotaUnavailable');
			case 'gpu_resident_volume_limit': return t('volumes.limit');
			case 'gpu_resident_volume_count_limit': return t('volumes.countLimit');
			case 'gpu_resident_volume_active_booking_required': return t('volumes.booking');
			case 'gpu_resident_volume_name_taken': return t('volumes.nameTaken');
			case 'gpu_resident_volume_revision_conflict': return t('volumes.changed');
			case 'gpu_resident_volume_create_unconfirmed': return t('volumes.unconfirmed');
			default: return t('volumes.failed');
		}
	}

	function stepText(step: string) {
		switch (step.replace(/_pending$/, '')) {
			case 'create': return t('volumes.stepCreate');
			case 'attach': case 'restore_attach': return t('volumes.stepAttach');
			case 'mount': case 'restore_mount': return t('volumes.stepMount');
			case 'unmount': case 'cleanup': case 'discard': return t('volumes.stepUnmount');
			case 'detach': return t('volumes.stepDetach');
			case 'extend': return t('volumes.stepExtend');
			case 'delete': return t('volumes.stepDelete');
			case 'restored': return t('volumes.stepRestored');
			default: return '';
		}
	}

	function actionText(action: Action) {
		return action === 'add' ? t('volumes.add') : action === 'extend' ? t('volumes.extend') : t('volumes.remove');
	}

	function show(action: Action, volume?: Volume) {
		dialog = { action, volume };
		name = '';
		size = '';
		dialogError = '';
		open = true;
	}

	async function mutate(retry?: Volume) {
		const scope = active;
		if (!scope || sending || (!retry && (!dialog || !valid))) return;
		sending = true;
		feedback = '';
		dialogError = '';
		const { action, volume } = dialog ?? {};
		const opts = { signal: scope.controller.signal, replayOnUnauthorized: false };
		const volumePath = (row: Volume) => `${scope.path}/${encodeURIComponent(row.id)}`;
		try {
			let row: Volume;
			if (retry) row = await api.post(`${volumePath(retry)}/retry`, {}, scope.token, scope.projectId, opts);
			else if (action === 'add') row = await api.post(scope.path, { name, size_gb: Number(size) }, scope.token, scope.projectId, opts);
			else if (action === 'extend' && volume) row = await api.post(`${volumePath(volume)}/extend`,
				{ size_gb: Number(size), revision: volume.revision }, scope.token, scope.projectId, opts);
			else if (action === 'remove' && volume) row = await api.delete(volumePath(volume), scope.token, scope.projectId,
				{ ...opts, jsonBody: { confirmation: name } });
			else return;
			if (scope.controller.signal.aborted) return;
			volumes = [...volumes.filter(existing => existing.id !== row.id), row];
			open = false;
			dialog = null;
			await refresh(scope);
		} catch (error) {
			if (scope.controller.signal.aborted) return;
			const text = errorText(error instanceof ApiError ? error.message : null);
			if (retry) feedback = text;
			else dialogError = text;
		} finally {
			if (!scope.controller.signal.aborted) sending = false;
		}
	}

	async function copy(row: Volume) {
		const scope = active;
		try {
			await navigator.clipboard.writeText(row.home_path ?? row.mount_path);
			if (!scope?.controller.signal.aborted) copied = row.id;
		} catch {
			if (!scope?.controller.signal.aborted) feedback = t('volumes.copyFailed');
		}
	}
</script>

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div>
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('volumes.title')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('volumes.persistent')}</p>
			</div>
			<Button size="sm" disabled={!canWrite || sending} onclick={() => show('add')}>{t('volumes.add')}</Button>
		</div>
		{#if !loading && !canWrite && !loadError}<p class="mt-2 text-sm text-ink-2">{t('volumes.booking')}</p>{/if}
		{#if loadError}
			<Alert tone="warning">
				{t('volumes.loadFailed')}
				{#snippet actions()}<Button variant="secondary" onclick={() => refresh()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if feedback}<Alert tone="danger">{feedback}</Alert>{/if}
		{#if loading}
			<LoadingState variant="section" />
		{:else if !volumes.length && !loadError}
			<p class="mt-4 text-sm text-ink-2">{t('volumes.empty')}</p>
		{:else}
			<ul class="mt-3 divide-y divide-line" role="list">
				{#each volumes as row (row.id)}
					<li class="min-w-0 space-y-2 py-3">
						<div class="flex flex-wrap items-center gap-2">
							<strong class="min-w-0 break-all">{row.name}</strong>
							<span class="text-sm text-ink-2">{t('row.disk', { value: number.format(row.size_gb) })}{#if row.target_size_gb} → {t('row.disk', { value: number.format(row.target_size_gb) })}{/if}</span>
							<Pill tone={row.status === 'ready' ? 'success' : row.status === 'error' ? 'danger' : 'neutral'}>
								{row.status === 'ready' ? t('volumes.ready') : row.status === 'error' ? t('volumes.error') : t('volumes.working')}
							</Pill>
						</div>
						{#if row.status !== 'ready'}
							<p class="text-sm text-ink-2" role="status">{stepText(row.step)}</p>
						{/if}
						{#if row.last_error_code}<Alert tone={row.status === 'ready' ? 'warning' : 'danger'}>{errorText(row.last_error_code)}</Alert>{/if}
						<div class="flex min-w-0 flex-wrap items-center gap-2">
							<code class="min-w-0 break-all text-sm">{row.home_path ?? row.mount_path}</code>
							<Button size="sm" variant="secondary" onclick={() => copy(row)}>{copied === row.id ? t('volumes.copied') : t('volumes.copy')}</Button>
						</div>
						<div class="flex flex-wrap gap-2">
							{#if row.is_owner && row.status === 'ready' && canWrite}<Button size="sm" variant="secondary" disabled={sending} onclick={() => show('extend', row)}>{t('volumes.extend')}</Button>{/if}
							{#if row.status === 'error' && (row.is_owner || row.operation === 'remove')}<Button size="sm" variant="secondary" disabled={sending} onclick={() => mutate(row)}>{t('volumes.retry')}</Button>{/if}
							{#if row.operation !== 'remove' && row.status !== 'working' && !['create_pending', 'attach_pending'].includes(row.step)
								&& (row.operation !== 'extend' || ['unmount', 'restored', 'mounted'].includes(row.step))}
								<Button size="sm" variant="danger-outline" disabled={sending} onclick={() => show('remove', row)}>{t('volumes.remove')}</Button>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		{/if}
	</Card>
</section>

{#if dialog}
	{@const action = dialog.action}
	<FormModal bind:open title={actionText(dialog.action)} submitting={sending}>
		<div class="space-y-3">
			{#if dialog.action === 'extend'}<Alert tone="warning">{t('volumes.extendWarning')}</Alert>{/if}
			{#if dialog.action === 'remove'}
				<Alert tone="danger">{t('volumes.removeWarning', { name: dialog.volume?.name ?? '' })}</Alert>
				<ConfirmTextField id={`${id}-name`} expected={dialog.volume?.name ?? ''} bind:value={name} label={t('volumes.confirmation')} disabled={sending} />
			{:else}
				{#if dialog.action === 'add'}
					<Field label={t('volumes.name')} for={`${id}-name`} help={t('volumes.nameRules')}>
						<TextInput id={`${id}-name`} bind:value={name} maxlength={48} disabled={sending} />
					</Field>
				{/if}
				<Field label={t('volumes.size')} for={`${id}-size`}>
					<TextInput id={`${id}-size`} bind:value={size} inputmode="numeric" disabled={sending} />
				</Field>
			{/if}
			{#if dialogError}<Alert tone="danger">{dialogError}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button>
			<Button variant={action === 'remove' ? 'danger' : 'primary'} disabled={!valid || sending} onclick={() => mutate()}>{actionText(action)}</Button>
		{/snippet}
	</FormModal>
{/if}
