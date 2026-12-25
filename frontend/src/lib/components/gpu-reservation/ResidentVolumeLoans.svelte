<script lang="ts">
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, Field, FormModal, Pill } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { Volume } from '$lib/types/volume';

	interface Loan {
		id: string;
		volume_id: string;
		name: string;
		size_gb: number;
		source_project_id: string;
		mount_path: string | null;
		/** The link in the user's home, or null when that name is taken there. */
		home_path?: string | null;
		/** The instance's own project holds the volume, so it never changes hands. */
		direct?: boolean;
		step: string;
		release_requested: boolean;
		last_error_code: string | null;
		is_owner: boolean;
	}
	interface Props {
		residentId: string;
		token: string;
		projectId: string;
		/** Project that owns the instance. The server names it to domain managers only. */
		instanceProjectId?: string | null;
		projects?: { id: string; name: string }[];
	}
	let { residentId, token, projectId, instanceProjectId = null, projects = [] }: Props = $props();
	const id = $props.id();
	let loans = $state<Loan[]>([]);
	let canBorrow = $state(false);
	let sameProject = $state(false);
	let loading = $state(true);
	let loadError = $state(false);
	let feedback = $state('');
	let copied = $state('');
	let sending = $state(false);
	let open = $state(false);
	let choices = $state<Volume[] | null>(null);
	let choicesError = $state(false);
	let chosen = $state('');
	let dialogError = $state('');
	let number = $derived(new Intl.NumberFormat(intlLocale()));
	let choice = $derived(choices?.find(volume => volume.id === chosen));
	let attached = $derived(Boolean(choice?.attachments.length));
	const ended = (row: Loan) => row.step === 'returned' || row.step === 'refused';
	const inUse = (row: Loan) => row.step === 'mounted' && !row.release_requested;
	const instanceProjectName = $derived(projects.find(item => item.id === instanceProjectId)?.name);
	const quotaNotice = $derived(sameProject ? t('loans.directNotice') : instanceProjectName
		? t('loans.quotaNotice', { project: instanceProjectName }) : t('loans.quotaNoticeGeneric'));
	const projectName = (project: string | null) => projects.find(item => item.id === project)?.name ?? project ?? '';

	interface Scope { controller: AbortController; path: string; token: string; projectId: string;
		timer?: ReturnType<typeof setTimeout>; read: number; choice: number }
	let active: Scope | undefined;

	$effect(() => {
		const scope: Scope = { controller: new AbortController(), token, projectId, read: 0, choice: 0,
			path: `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/volumes/loans` };
		active = scope;
		loans = [];
		canBorrow = false;
		sameProject = false;
		loading = true;
		loadError = false;
		open = false;
		choices = null;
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
			const data = await api.get<{ loans: Loan[]; can_borrow: boolean; same_project: boolean }>(scope.path, scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (scope.controller.signal.aborted || read !== scope.read) return;
			loans = data.loans;
			canBorrow = data.can_borrow;
			sameProject = data.same_project;
			loadError = false;
		} catch {
			if (scope.controller.signal.aborted || read !== scope.read) return;
			loadError = true;
		} finally {
			if (!scope.controller.signal.aborted && read === scope.read) {
				loading = false;
				// The slow refresh also notices that a booking ended and the volume is going home.
				scope.timer = setTimeout(() => { void refresh(scope); }, loans.some(row => !ended(row) && !inUse(row)) ? 4000 : 30000);
			}
		}
	}

	function errorText(code: string | null) {
		switch (code) {
			case 'gpu_volume_loan_attached': return t('loans.attached');
			case 'gpu_volume_loan_permission': return t('loans.permission');
			case 'gpu_volume_loan_multiattach': return t('loans.multiattach');
			case 'gpu_volume_loan_bootable':
			case 'gpu_volume_loan_encrypted':
			case 'gpu_volume_loan_snapshots': return t('loans.unsupported');
			case 'gpu_volume_loan_pending_transfer': return t('loans.pendingTransfer');
			case 'gpu_volume_loan_managed': return t('loans.managed');
			case 'gpu_volume_loan_home_blocked': return t('volumes.homeBlocked');
			case 'gpu_volume_loan_already_borrowed': return t('loans.alreadyBorrowed');
			case 'gpu_volume_loan_count_limit': return t('loans.countLimit');
			case 'gpu_volume_loan_not_found':
			case 'gpu_volume_loan_identity':
			case 'gpu_volume_loan_unavailable':
			case 'gpu_volume_loan_source_unavailable': return t('loans.unavailable');
			case 'gpu_volume_loan_return_unavailable': return t('loans.returnUnavailable');
			case 'gpu_volume_loan_source_quota': return t('loans.sourceQuota');
			case 'gpu_volume_loan_transfer_wait': return t('loans.transferWait');
			case 'gpu_volume_loan_transfer_refused': return t('loans.transferRefused');
			case 'gpu_volume_loan_attach_failed':
			case 'gpu_volume_loan_mount_failed': return t('loans.mountFailed');
			case 'gpu_volume_loan_filesystem': return t('loans.filesystem');
			case 'gpu_volume_loan_busy': return t('loans.busy');
			case 'gpu_volume_loan_return_quota': return t('loans.returnQuota');
			case 'gpu_volume_loan_return_blocked':
			case 'gpu_volume_loan_unmount_blocked': return t('loans.returnBlocked');
			case 'gpu_volume_loan_volume_missing': return t('loans.volumeMissing');
			case 'gpu_resident_volume_quota': return t('volumes.quota');
			case 'gpu_resident_volume_quota_unavailable': return t('volumes.quotaUnavailable');
			case 'gpu_resident_volume_active_booking_required': return t('loans.booking');
			default: return t('loans.failed');
		}
	}

	function stepText(row: Loan) {
		if (row.step.startsWith('out_')) return t('loans.stepTransfer');
		if (row.step.startsWith('back_')) return t('loans.stepReturn');
		switch (row.step.replace(/_pending$/, '')) {
			case 'attach': return t('volumes.stepAttach');
			case 'mount': return t('loans.stepMount');
			case 'mounted': case 'unmount': return t('volumes.stepUnmount');
			case 'detach': return t('volumes.stepDetach');
			default: return '';
		}
	}

	const going = (row: Loan) => row.release_requested || /^(back_|unmount|detach)/.test(row.step);

	function stateText(row: Loan) {
		if (row.step === 'returned') return t('loans.returned');
		if (row.step === 'refused') return t('loans.refused');
		if (inUse(row)) return t('loans.inUse');
		return going(row) ? t('loans.returning') : t('loans.preparing');
	}

	async function choose() {
		const scope = active;
		if (!scope) return;
		const read = ++scope.choice;
		choices = null;
		choicesError = false;
		chosen = '';
		dialogError = '';
		open = true;
		try {
			const rows = await api.get<Volume[]>('/api/v1/volumes', scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (!scope.controller.signal.aborted && read === scope.choice) choices = rows;
		} catch {
			if (!scope.controller.signal.aborted && read === scope.choice) choicesError = true;
		}
	}

	async function send(row?: Loan) {
		const scope = active;
		if (!scope || sending || (!row && (!choice || attached))) return;
		sending = true;
		feedback = '';
		dialogError = '';
		const opts = { signal: scope.controller.signal, replayOnUnauthorized: false };
		try {
			const saved = row
				? await api.post<Loan>(`${scope.path}/${encodeURIComponent(row.id)}/release`, {}, scope.token, scope.projectId, opts)
				: await api.post<Loan>(scope.path, { volume_id: chosen }, scope.token, scope.projectId, opts);
			if (scope.controller.signal.aborted) return;
			loans = [saved, ...loans.filter(existing => existing.id !== saved.id)];
			if (!row) open = false;
			await refresh(scope);
		} catch (error) {
			if (scope.controller.signal.aborted) return;
			const text = errorText(error instanceof ApiError ? error.message : null);
			if (row) feedback = text;
			else dialogError = text;
		} finally {
			if (!scope.controller.signal.aborted) sending = false;
		}
	}

	async function copy(row: Loan) {
		const scope = active;
		const path = row.home_path ?? row.mount_path;
		if (!path) return;
		try {
			await navigator.clipboard.writeText(path);
			if (!scope?.controller.signal.aborted) copied = row.id;
		} catch {
			if (!scope?.controller.signal.aborted) feedback = t('volumes.copyFailed');
		}
	}
</script>

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0 flex-1 basis-64">
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('loans.title')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('loans.about')}</p>
				<p class="mt-1 break-words text-sm text-ink-2">{quotaNotice}</p>
			</div>
			<Button size="sm" disabled={!canBorrow || sending} onclick={choose}>{t('loans.borrow')}</Button>
		</div>
		{#if !loading && !canBorrow && !loadError}
			<p class="mt-2 text-sm text-ink-2">{t('loans.booking')}</p>
		{/if}
		{#if loadError}
			<Alert tone="warning">
				{t('loans.loadFailed')}
				{#snippet actions()}<Button variant="secondary" onclick={() => refresh()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if feedback}<Alert tone="danger">{feedback}</Alert>{/if}
		{#if loading}
			<LoadingState variant="section" />
		{:else if !loans.length && !loadError}
			<p class="mt-4 text-sm text-ink-2">{t('loans.empty')}</p>
		{:else}
			<ul class="mt-3 divide-y divide-line" role="list">
				{#each loans as row (row.id)}
					<li class="min-w-0 space-y-2 py-3">
						<div class="flex flex-wrap items-center gap-2">
							<strong class="min-w-0 break-all">{row.name}</strong>
							<span class="text-sm text-ink-2">{t('row.disk', { value: number.format(row.size_gb) })}</span>
							<Pill tone={inUse(row) ? 'success' : row.step === 'refused' ? 'danger' : 'neutral'}>{stateText(row)}</Pill>
						</div>
						<p class="break-words text-sm text-ink-2">{t('loans.source', { project: projectName(row.source_project_id) })}</p>
						{#if !ended(row) && !inUse(row)}<p class="text-sm text-ink-2" role="status">{stepText(row)}</p>{/if}
						{#if row.last_error_code}<Alert tone={ended(row) ? 'danger' : 'warning'}>{errorText(row.last_error_code)}</Alert>{/if}
						{#if row.mount_path}
							<div class="flex min-w-0 flex-wrap items-center gap-2">
								<code class="min-w-0 break-all text-sm">{row.home_path ?? row.mount_path}</code>
								<Button size="sm" variant="secondary" onclick={() => copy(row)}>{copied === row.id ? t('volumes.copied') : t('volumes.copy')}</Button>
							</div>
						{/if}
						{#if !ended(row)}
							{#if !going(row)}
								<Button size="sm" variant="secondary" disabled={sending} onclick={() => send(row)}>{row.direct ? t('loans.detach') : t('loans.release')}</Button>
							{:else if row.last_error_code}
								<Button size="sm" variant="secondary" disabled={sending} onclick={() => send(row)}>{t('loans.retryNow')}</Button>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	</Card>
</section>

<FormModal bind:open title={t('loans.borrow')} submitting={sending}>
	<div class="space-y-3">
		<Alert tone={sameProject ? 'info' : 'warning'}>{quotaNotice}</Alert>
		{#if choicesError}
			<Alert tone="danger">{t('loans.choicesFailed')}</Alert>
		{:else if !choices}
			<LoadingState variant="section" />
		{:else if !choices.length}
			<p class="text-sm text-ink-2">{t('loans.noChoices')}</p>
		{:else}
			<Field label={t('loans.choose', { project: projectName(projectId) })} for={`${id}-volume`} help={sameProject ? t('loans.chooseHelpDirect') : t('loans.chooseHelp')}>
				<SelectInput id={`${id}-volume`} bind:value={chosen} disabled={sending}>
					<option value="" disabled></option>
					{#each choices as volume (volume.id)}
						<option value={volume.id}>{volume.name || volume.id} · {t('row.disk', { value: number.format(volume.size) })}</option>
					{/each}
				</SelectInput>
			</Field>
			{#if attached}<Alert tone="danger">{t('loans.attached')}</Alert>{/if}
		{/if}
		{#if dialogError}<Alert tone="danger">{dialogError}</Alert>{/if}
	</div>
	{#snippet actions()}
		<Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button>
		<Button disabled={!choice || attached || sending} onclick={() => send()}>{t('loans.borrow')}</Button>
	{/snippet}
</FormModal>
