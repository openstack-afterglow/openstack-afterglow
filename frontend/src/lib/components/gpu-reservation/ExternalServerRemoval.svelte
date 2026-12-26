<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button } from '$lib/components/ui';
	import ConfirmTextField from '$lib/components/ui/ConfirmTextField.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
	import { auth } from '$lib/stores/auth';
	import type { ExternalServerRemovalPreview, ResidentInstance } from '$lib/types/gpuReservation';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { residentErrorText } from '$lib/utils/residentStatus';
	import CommandBlock from './CommandBlock.svelte';

	let { resident = $bindable(null), onchanged }: { resident: ResidentInstance | null; onchanged: () => void | Promise<void> } = $props();
	const id = $props.id();
	const scope = $derived(sessionScopeKey($auth));
	let preview = $state.raw<ExternalServerRemovalPreview | null>(null);
	let failed = $state(false);
	let error = $state('');
	let name = $state('');
	let force = $state(false);
	let sending = $state(false);
	let read = 0;

	const open = $derived(preview?.bookings.filter((row) => row.access_open && row.user).map((row) => row.user).join(', ') ?? '');
	// A server that answers withdraws the access itself; only one that does not may be dropped with the access open.
	const abandons = $derived(preview !== null && !preview.reachable);
	const valid = $derived(Boolean(resident && preview && name === resident.name && (abandons ? force : !preview.bookings.length)));

	$effect(() => {
		void scope;
		if (!resident) return;
		name = '';
		force = false;
		error = '';
		void load(resident.resident_id);
	});

	async function load(residentId: string): Promise<void> {
		const mine = ++read;
		const { token, projectId } = $auth;
		preview = null;
		failed = false;
		if (!token || !projectId) return;
		try {
			const answer = await api.get<ExternalServerRemovalPreview>(`${EXTERNAL_SERVERS}/${encodeURIComponent(residentId)}/removal`, token, projectId, { refresh: true });
			if (mine === read) preview = answer;
		} catch {
			if (mine === read) failed = true;
		}
	}

	async function remove(): Promise<void> {
		const target = resident;
		const seen = preview;
		const owner = scope;
		const { token, projectId } = $auth;
		if (!target || !seen || !valid || sending || !token || !projectId) return;
		sending = true;
		error = '';
		const path = encodeURIComponent(target.resident_id);
		try {
			await apiMut(t('removal.action'), () => withLocalizedReservationErrors(() => abandons
				? api.post(`${EXTERNAL_SERVERS}/${path}/abandon`, { confirmation: name, booking_ids: seen.bookings.map((row) => row.id) }, token, projectId)
				: api.delete(`/api/v1/gpu-reservations/resident-instances/${path}`, token, projectId),
			), { successMessage: t('removal.done', { name: target.name }) });
			if (scope !== owner) return;
			resident = null;
			await onchanged();
		} catch (caught) {
			if (scope !== owner || resident !== target) return;
			error = reservationErrorText(caught, t('error.other'));
			force = false;
			await load(target.resident_id);
		} finally {
			sending = false;
		}
	}
</script>

{#if resident}
	{@const target = resident}
	<FormModal open title={t('removal.title', { name: target.name })} submitting={sending} onClose={() => { resident = null; }}>
		<div class="space-y-4 text-sm text-ink-1">
			<p>{t('removal.help')}</p>
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if failed}
				<Alert tone="warning">
					{t('removal.loadFailed')}
					{#snippet actions()}<Button size="sm" variant="secondary" onclick={() => void load(target.resident_id)}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
				</Alert>
			{:else if !preview}
				<LoadingState variant="section" />
			{:else}
				{#if preview.reachable}
					<p>{t('removal.reachable')}</p>
					{#if preview.bookings.length}<Alert tone="warning">{t('removal.openFirst', { count: preview.bookings.length })}</Alert>{/if}
				{:else}
					<Alert tone="danger">
						<p>{t('removal.unreachable')}</p>
						{#if preview.error_code}<p class="mt-1">{residentErrorText(preview.error_code)}</p>{/if}
						{#if open}<p class="mt-2 break-words">{t('removal.open', { accounts: open })}</p>{/if}
						{#if preview.bookings.length}<p class="mt-2">{t('removal.bookings', { count: preview.bookings.length })}</p>{/if}
					</Alert>
				{/if}
				<div>
					<h3 class="font-medium text-ink-0">{t('removal.remains')}</h3>
					<ul class="mt-1 list-disc space-y-1 break-words ps-5">
						<li>{t('removal.management', { account: preview.management_account })}</li>
						{#if preview.accounts.length}<li>{t('removal.accounts', { accounts: preview.accounts.join(', ') })}</li>{/if}
						<li>{t('removal.files')}</li>
					</ul>
				</div>
				<div class="space-y-2">
					<p>{t('removal.cleanup')}</p>
					<CommandBlock command={preview.cleanup_command} label={t('removal.action')} />
				</div>
				{#if abandons}
					<label class="flex min-h-11 items-center gap-2 text-ink-0">
						<input type="checkbox" class="shrink-0 accent-accent" bind:checked={force} disabled={sending} />
						{t('removal.force')}
					</label>
				{/if}
				<ConfirmTextField id={`${id}-name`} expected={target.name} bind:value={name} disabled={sending} />
			{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { resident = null; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!valid || sending} onclick={() => void remove()}>{t('removal.action')}</Button>
		{/snippet}
	</FormModal>
{/if}
