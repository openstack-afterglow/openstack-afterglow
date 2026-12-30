<script lang="ts">
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, Field, FormModal, Pill, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tv } from '$lib/i18n/ns/volume';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { getStatusLabel } from '$lib/config/statusColors';
	import type { Volume } from '$lib/types/volume';
	import GpuTutorialStart from './GpuTutorialStart.svelte';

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
		/** Made for this booking and not formatted yet. */
		initialize?: boolean;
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
		/** Inside the dialog of a booking: forms open in place and the project's volumes are listed. */
		embedded?: boolean;
		/** The booking has not started, so there is nothing to attach to yet. */
		waiting?: boolean;
	}
	let { residentId, token, projectId, instanceProjectId = null, projects = [], embedded = false, waiting = false }: Props = $props();
	const id = $props.id();
	let loans = $state<Loan[]>([]);
	let canBorrow = $state(false);
	let sameProject = $state(false);
	let loading = $state(true);
	let loadError = $state(false);
	let feedback = $state('');
	let copied = $state('');
	let sending = $state(false);
	let sharedWrites = $state(false);
	let form = $state<'attach' | 'create'>('attach');
	let open = $state(false);
	let consent = $state(false);
	let newName = $state('');
	let newSize = $state('10');
	let several = $state(false);
	let choices = $state<Volume[] | null>(null);
	let choicesError = $state(false);
	let clone = $state(false);
	let cloneAccepted = $state(false);
	let cloneStage = $state('');
	let chosen = $state('');
	let dialogError = $state('');
	let number = $derived(new Intl.NumberFormat(intlLocale()));
	let choice = $derived(choices?.find(volume => volume.id === chosen));
	let attached = $derived(Boolean(choice?.attachments.length));
	const shared = $derived(choice?.multiattach === true && !sharedWrites);
	const sizeValid = $derived(/^\d+$/.test(newSize.trim()) && Number(newSize) >= 1 && Number(newSize) <= 16384);
	// A copy for this server alone. The original stays where it is, even while another instance uses it.
	const cloneInUse = $derived(choice?.status === 'in-use');
	const cloneReady = $derived(choice?.status === 'available' || (cloneInUse && cloneAccepted));
	const complete = $derived((sameProject || consent) && !sending
		&& (form === 'create' ? Boolean(newName.trim()) && sizeValid && (!several || sharedWrites) : Boolean(choice) && !shared && (clone ? cloneReady : !attached)));
	const formTitle = $derived(form === 'create' ? t('loans.newVolume') : t('loans.borrow'));
	const modeText = (volume: Volume) => volume.multiattach === true ? t('loans.several')
		: volume.multiattach === false ? t('loans.single') : t('loans.modeUnknown');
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
		if (embedded) void loadChoices(scope);
		return () => { scope.controller.abort(); clearTimeout(scope.timer); };
	});

	async function refresh(scope = active) {
		if (!scope || scope.controller.signal.aborted) return;
		clearTimeout(scope.timer);
		const read = ++scope.read;
		try {
			const data = await api.get<{ loans: Loan[]; can_borrow: boolean; same_project: boolean; shared_writes?: boolean }>(scope.path, scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (scope.controller.signal.aborted || read !== scope.read) return;
			loans = data.loans;
			canBorrow = data.can_borrow;
			sameProject = data.same_project;
			sharedWrites = data.shared_writes === true;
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
			case 'gpu_volume_loan_transfer_consent': return t('loans.consentRequired');
			case 'gpu_volume_loan_cluster_filesystem_required': return t('loans.severalUnavailable');
			case 'gpu_volume_loan_multiattach_type': return t('loans.multiattachType');
			case 'gpu_volume_loan_project_quota': return t('loans.projectQuota');
			case 'gpu_volume_loan_create_refused': return t('loans.createRefused');
			case 'gpu_volume_loan_create_unconfirmed': return t('loans.createUnconfirmed');
			case 'gpu_volume_loan_created_not_attached': return t('loans.createdNotAttached');
			case 'gpu_volume_loan_create_failed': return t('loans.createFailed');
			case 'gpu_volume_loan_clone_unready': return t('loans.cloneUnready');
			case 'volume_clone_state': case 'volume_clone_in_use': return tv('cloneModal.state');
			case 'volume_clone_quota': return tv('cloneModal.quota');
			case 'volume_clone_quota_unavailable': return tv('cloneModal.quotaUnavailable');
			case 'volume_clone_unconfirmed': return tv('cloneModal.unconfirmed');
			case 'gpu_volume_loan_not_new': return t('loans.notNew');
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
			case 'new': return t('volumes.stepCreate');
			case 'attach': return t('volumes.stepAttach');
			case 'mount': return row.initialize ? t('loans.stepFormat') : t('loans.stepMount');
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

	function show(next: 'attach' | 'create') {
		if (!active) return;
		form = next;
		chosen = '';
		consent = false;
		several = false;
		clone = cloneAccepted = false;
		dialogError = '';
		open = true;
		if (next === 'attach') void loadChoices(active);
	}

	async function loadChoices(scope: Scope) {
		const read = ++scope.choice;
		if (!embedded) choices = null;
		choicesError = false;
		try {
			const rows = await api.get<Volume[]>('/api/v1/volumes', scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (!scope.controller.signal.aborted && read === scope.choice) choices = rows;
		} catch {
			if (!scope.controller.signal.aborted && read === scope.choice) choicesError = true;
		}
	}

	/** Clones the chosen volume and waits until it can be attached. The copy belongs to the user's project. */
	async function copyOf(scope: Scope, source: Volume): Promise<string> {
		const opts = { signal: scope.controller.signal };
		cloneStage = tv('cloneModal.accepted', { name: source.name || source.id });
		const name = `${(source.name || source.id.slice(0, 8)).slice(0, 240)}-copy`;
		const copy = await api.post<Volume>(`/api/v1/volumes/${encodeURIComponent(source.id)}/clone`,
			{ name, size_gb: source.size, allow_in_use: source.status === 'in-use' && cloneAccepted }, scope.token, scope.projectId, { ...opts, replayOnUnauthorized: false });
		// From here on the copy exists: a second try must attach it, not make another one.
		clone = false;
		choices = [copy, ...(choices ?? []).filter(volume => volume.id !== copy.id)];
		chosen = copy.id;
		cloneStage = t('loans.cloning', { name });
		let current = copy;
		for (let tries = 0; current.status !== 'available'; tries += 1) {
			if (current.status === 'error' || tries >= 150) throw new ApiError(409, 'gpu_volume_loan_clone_unready');
			await new Promise(resolve => setTimeout(resolve, 4000));
			if (scope.controller.signal.aborted) return copy.id;
			current = await api.get<Volume>(`/api/v1/volumes/${encodeURIComponent(copy.id)}`, scope.token, scope.projectId, { ...opts, refresh: true });
		}
		return copy.id;
	}

	async function send(row?: Loan) {
		const scope = active;
		if (!scope || sending || (!row && !complete)) return;
		sending = true;
		feedback = '';
		dialogError = '';
		const opts = { signal: scope.controller.signal, replayOnUnauthorized: false };
		try {
			const saved = row
				? await api.post<Loan>(`${scope.path}/${encodeURIComponent(row.id)}/release`, {}, scope.token, scope.projectId, opts)
				: form === 'create'
					? await api.post<Loan>(`${scope.path}/new`, { name: newName.trim(), size_gb: Number(newSize), multiattach: several, accept_transfer: consent }, scope.token, scope.projectId, opts)
					: await api.post<Loan>(scope.path, { volume_id: clone && choice ? await copyOf(scope, choice) : chosen, accept_transfer: consent }, scope.token, scope.projectId, opts);
			if (scope.controller.signal.aborted) return;
			loans = [saved, ...loans.filter(existing => existing.id !== saved.id)];
			if (!row) { open = false; newName = ''; }
			if (embedded) void loadChoices(scope);
			await refresh(scope);
		} catch (error) {
			if (scope.controller.signal.aborted) return;
			const text = errorText(error instanceof ApiError ? error.message : null);
			if (row) feedback = text;
			else dialogError = text;
			// Creating may have succeeded before the answer failed; the list then shows it.
			if (embedded && !row && form === 'create') void loadChoices(scope);
		} finally {
			if (!scope.controller.signal.aborted) sending = false;
			cloneStage = '';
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

<section aria-labelledby={`${id}-title`} data-tour="gpu-volumes">
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0 flex-1 basis-64">
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('loans.title')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('loans.about')}</p>
				<p class="mt-1 break-words text-sm text-ink-2">{quotaNotice}</p>
			</div>
			<div class="flex flex-wrap gap-2">
				{#if embedded}<GpuTutorialStart tour="gpu-volume" />{/if}
				<Button size="sm" variant="secondary" disabled={!canBorrow || sending} onclick={() => show('attach')}>{t('loans.borrow')}</Button>
				<Button size="sm" dataTour="gpu-volume-create" disabled={!canBorrow || sending} onclick={() => show('create')}>{t('loans.newVolume')}</Button>
			</div>
		</div>
		{#if !loading && !canBorrow && !loadError}
			<p class="mt-2 text-sm text-ink-2">{waiting ? t('loans.waiting') : t('loans.booking')}</p>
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
		{#if embedded}
			{#if open}
				<div class="mt-4 rounded-lg border border-line p-4" role="group" aria-label={formTitle} data-tour="gpu-volume-form">
					<h3 class="mb-3 font-semibold text-ink-0">{formTitle}</h3>
					{@render body()}
					<div class="mt-4 flex flex-wrap justify-end gap-2">{@render buttons()}</div>
				</div>
			{/if}
			<h3 class="mt-4 font-semibold text-ink-0">{t('loans.list')}</h3>
			<p class="mt-1 text-sm text-ink-2">{t('loans.writeAdvice')} <a class="text-accent underline" href="/dashboard/volumes">{t('loans.cloneLink')}</a></p>
			{#if choicesError}
				<Alert tone="warning">{t('loans.choicesFailed')}</Alert>
			{:else if !choices}
				<LoadingState variant="section" />
			{:else if !choices.length}
				<p class="mt-2 text-sm text-ink-2">{t('loans.noChoices')}</p>
			{:else}
				<ul class="mt-2 max-h-64 divide-y divide-line overflow-y-auto">
					{#each choices as volume (volume.id)}
						<li class="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
							<strong class="min-w-0 break-all font-medium text-ink-0">{volume.name || volume.id}</strong>
							<span class="text-ink-2">{t('row.disk', { value: number.format(volume.size) })}</span>
							{#if volume.volume_type}<span class="text-ink-2">{t('loans.type', { type: volume.volume_type })}</span>{/if}
							<Pill tone={volume.multiattach ? 'warning' : 'neutral'}>{modeText(volume)}</Pill>
							<span class="text-ink-2">{getStatusLabel(volume.status, 'volume')}</span>
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	</Card>
</section>

{#snippet body()}
	<!-- The booking dialog is itself a form: Enter must act here, not there. -->
	<div class="space-y-3" role="none" onkeydown={(event) => {
		if (event.key !== 'Enter' || !(event.target instanceof HTMLInputElement) || event.target.type !== 'text') return;
		event.preventDefault();
		void send();
	}}>
		{#if form === 'create'}
			<p class="text-sm text-ink-2">{t('loans.newHelp')}</p>
			<Field label={t('volumes.name')} for={`${id}-new-name`} required>
				<TextInput id={`${id}-new-name`} bind:value={newName} maxlength={255} disabled={sending} />
			</Field>
			<Field label={t('volumes.size')} for={`${id}-new-size`} required>
				<TextInput id={`${id}-new-size`} bind:value={newSize} inputmode="numeric" ariaInvalid={!sizeValid} disabled={sending} />
			</Field>
			<fieldset class="space-y-1">
				<legend class="text-sm font-medium text-ink-1">{t('loans.mode')}</legend>
				<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-mode`} checked={!several} onchange={() => { several = false; }} disabled={sending} />{t('loans.single')}</label>
				<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-mode`} checked={several} onchange={() => { several = true; }} disabled={sending || !sharedWrites} />{t('loans.several')}</label>
				<p class="text-sm text-ink-2">{#if !sharedWrites}{t('loans.severalUnavailable')} {/if}{t('loans.writeAdvice')}</p>
			</fieldset>
		{:else if choicesError}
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
						<option value={volume.id}>{volume.name || volume.id} · {t('row.disk', { value: number.format(volume.size) })} · {modeText(volume)}</option>
					{/each}
				</SelectInput>
			</Field>
			{#if choice && !shared}
				<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={clone} disabled={sending} />{t('loans.useClone')}</label>
				{#if clone}
					<p class="text-sm text-ink-2">{t('loans.useCloneHelp')}</p>
					{#if cloneInUse}
						<Alert tone="warning">{tv('cloneModal.inUse')}</Alert>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={cloneAccepted} disabled={sending} />{tv('cloneModal.acceptInUse')}</label>
					{/if}
				{/if}
			{/if}
			{#if cloneStage}<p class="text-sm text-ink-2" role="status">{cloneStage}</p>{/if}
			{#if attached && !clone}<Alert tone="danger">{t('loans.attached')}</Alert>
			{:else if shared}<Alert tone="danger">{t('loans.severalUnavailable')}</Alert>{/if}
		{/if}
		<Alert tone={sameProject ? 'info' : 'warning'}><p>{quotaNotice}</p></Alert>
		{#if !sameProject}
			<p class="text-sm text-ink-2">{t('loans.consentWhy')}</p>
			<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={consent} disabled={sending} />{t('loans.consent')}</label>
		{/if}
		{#if dialogError}<Alert tone="danger">{dialogError}</Alert>{/if}
	</div>
{/snippet}

{#snippet buttons()}
	<span data-tour="gpu-volume-cancel"><Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button></span>
	<Button dataTour="gpu-volume-submit" disabled={!complete} ariaBusy={sending} onclick={() => send()}>{formTitle}</Button>
{/snippet}

{#if !embedded}
	<FormModal bind:open title={formTitle} submitting={sending}>
		{@render body()}
		{#snippet actions()}{@render buttons()}{/snippet}
	</FormModal>
{/if}
