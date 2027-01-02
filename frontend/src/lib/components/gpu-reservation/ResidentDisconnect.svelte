<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, ConfirmTextField, Field, FormModal, TextareaInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t } from '$lib/i18n/ns/gpu-leave';
	import { auth } from '$lib/stores/auth';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import type { DisconnectPreview } from '$lib/types/residentLeave';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { blockerText } from '$lib/utils/residentLeave';
	import { residentErrorText } from '$lib/utils/residentStatus';
	import CommandBlock from './CommandBlock.svelte';

	/** Ends the management. The server keeps running, whatever kind it is; nothing here can delete it. */
	let { resident = $bindable(null), onchanged }: { resident?: ResidentInstance | null; onchanged: () => void | Promise<void> } = $props();
	const id = $props.id();
	const scope = $derived(sessionScopeKey($auth));
	const path = $derived(resident ? `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(resident.resident_id)}/disconnect` : '');
	const PUBLIC_KEY = /^(ssh-ed25519|ssh-rsa|ecdsa-sha2-\S+|sk-\S+) [A-Za-z0-9+/=]{40,}( .*)?$/;
	// These end together with a server that cannot be cleaned; everything else has to be settled first.
	const ENDED: ReadonlySet<string> = new Set(['bookings', 'access_open']);

	let preview = $state.raw<DisconnectPreview | null>(null);
	let failed = $state(false);
	let error = $state('');
	let name = $state('');
	let deleteHomes = $state(false);
	let publicKey = $state('');
	let force = $state(false);
	let sending = $state(false);
	let read = 0;

	const internal = $derived(resident?.management !== 'external');
	const abandons = $derived(preview !== null && preview.can_abandon && (force || !preview.reachable));
	const blockers = $derived((preview?.blockers ?? []).filter((code) => !abandons || !ENDED.has(code)));
	const count = $derived(preview?.accounts.length ?? 0);
	const accounts = $derived(preview?.accounts.join(', ') ?? '');
	const open = $derived(preview?.bookings.filter((row) => row.access_open && row.user).map((row) => row.user).join(', ') ?? '');
	const keyReady = $derived(!preview?.needs_key || (preview.login_user !== null && PUBLIC_KEY.test(publicKey.trim())));
	const valid = $derived(Boolean(resident && preview && !blockers.length && name === resident.name && (abandons ? force : preview.reachable && keyReady)));

	$effect(() => {
		void path;
		void scope;
		error = '';
		publicKey = '';
		sending = false;
		untrack(() => void load());
		return () => { read += 1; };
	});

	async function load(): Promise<void> {
		const mine = ++read;
		preview = null;
		failed = false;
		name = '';
		deleteHomes = false;
		force = false;
		const { token, projectId } = $auth;
		if (!path || !token || !projectId) return;
		try {
			const answer = await api.get<DisconnectPreview>(path, token, projectId, { refresh: true });
			if (mine === read) preview = answer;
		} catch {
			if (mine === read) failed = true;
		}
	}

	async function send(): Promise<void> {
		const { token, projectId } = $auth;
		const target = resident;
		const seen = preview;
		const owner = scope;
		const gives = abandons;
		if (!target || !seen || !valid || sending || !token || !projectId) return;
		sending = true;
		error = '';
		try {
			await apiMut(t('action.disconnect'), () => withLocalizedReservationErrors(() => gives
				? api.post(`${path}/abandon`, { confirmation: name, booking_ids: seen.bookings.map((row) => row.id) }, token, projectId)
				: api.post(path, {
					confirmation: name, delete_homes: deleteHomes, ...(seen.needs_key ? { ssh_public_key: publicKey.trim() } : {}),
				}, token, projectId),
			), { successMessage: gives ? t('abandon.done', { name: target.name }) : t('started', { name: target.name }) });
			if (scope !== owner) return;
			resident = null;
			await onchanged();
		} catch (caught) {
			if (scope !== owner || resident !== target) return;
			error = reservationErrorText(caught, t('error.retrying'));
			await load();
		} finally {
			if (scope === owner) sending = false;
		}
	}
</script>

{#if resident}
	{@const target = resident}
	<FormModal open title={t('disconnect.title', { name: target.name })} submitting={sending} onClose={() => { resident = null; }}>
		<div class="space-y-4 text-sm text-ink-1">
			<p>{internal ? t('disconnect.internal') : t('disconnect.external')}</p>
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if failed}
				<Alert tone="warning">
					{te('removal.loadFailed')}
					{#snippet actions()}<Button size="sm" variant="secondary" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
				</Alert>
			{:else if !preview}
				<LoadingState variant="section" />
			{:else}
				{#if blockers.length}
					<Alert tone="warning" title={t('blocked')}>
						<ul class="list-disc space-y-1 ps-5">
							{#each blockers as code (code)}<li>{blockerText(code) ?? t('error.retrying')}</li>{/each}
						</ul>
						{#snippet actions()}<Button size="sm" variant="secondary" disabled={sending} onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
					</Alert>
				{/if}
				{#if !preview.reachable}
					<Alert tone="danger">
						<p>{te('removal.unreachable')}</p>
						{#if preview.error_code}<p class="mt-1">{residentErrorText(preview.error_code)}</p>{/if}
					</Alert>
				{:else if preview.disconnecting && target.last_error_code}
					<Alert tone="warning"><p>{t('abandon.stuck')}</p><p class="mt-1">{residentErrorText(target.last_error_code)}</p></Alert>
				{/if}
				{#if preview.reachable && !abandons}
					<section aria-labelledby={`${id}-removes`}>
						<h3 id={`${id}-removes`} class="font-medium text-ink-0">{t('removes')}</h3>
						<ul class="mt-1 list-disc space-y-1 break-words ps-5">
							{#if count}<li>{t('removes.accounts', { count, accounts })}</li>{/if}
							{#if count && deleteHomes}<li>{t('removes.homes', { count })}</li>{/if}
							<li>{t('removes.settings')}</li>
							{#if preview.shared_volumes}<li>{t('removes.shared')}</li>{/if}
							{#if preview.management === 'delete'}<li>{t('removes.management', { account: preview.management_account })}</li>
							{:else if preview.management === 'keep'}<li>{t('removes.key', { account: preview.management_account })}</li>{/if}
							{#if target.management === 'managed' || !target.management}<li>{t('removes.cloud')}</li>{/if}
						</ul>
					</section>
					<section aria-labelledby={`${id}-keeps`}>
						<h3 id={`${id}-keeps`} class="font-medium text-ink-0">{t('keeps')}</h3>
						<ul class="mt-1 list-disc space-y-1 break-words ps-5">
							{#if count && !deleteHomes}<li>{t('keeps.homes', { count })}</li>{/if}
							<li>{t('keeps.existing')}</li>
							{#if preview.management === 'keep' && preview.management_reason}<li>{t(`reason.${preview.management_reason}`)}</li>{/if}
							{#if preview.packages || preview.shared_volumes}<li>{t('keeps.packages')}</li>{/if}
							{#if internal}<li>{t('keeps.instance')}</li>{/if}
						</ul>
					</section>
					{#if preview.private_only}<Alert tone="warning">{t('privateOnly')}</Alert>{/if}
					{#if count}
						<label class="flex min-h-11 items-center gap-2 text-ink-0">
							<input type="checkbox" class="shrink-0 accent-accent" bind:checked={deleteHomes} disabled={sending} onchange={() => { name = ''; }} />
							{t('homes.option', { count })}
						</label>
						{#if deleteHomes}<Alert tone="danger">{t('homes.warning')}</Alert>{/if}
					{/if}
					{#if preview.needs_key}
						{#if preview.login_user}
							<Field label={t('key.label', { account: preview.login_user })} for={`${id}-key`} help={t('key.help')} required>
								<TextareaInput id={`${id}-key`} rows={3} bind:value={publicKey} disabled={sending} maxlength={4096} placeholder="ssh-ed25519 AAAA…" ariaDescribedBy={`${id}-key-message`} />
							</Field>
						{:else}
							<Alert tone="danger">{t('key.none')}</Alert>
						{/if}
					{/if}
				{:else if abandons}
					<section aria-labelledby={`${id}-remains`}>
						<h3 id={`${id}-remains`} class="font-medium text-ink-0">{te('removal.remains')}</h3>
						<ul class="mt-1 list-disc space-y-1 break-words ps-5">
							<li>{te('removal.management', { account: preview.management_account })}</li>
							{#if count}<li>{te('removal.accounts', { accounts })}</li>{/if}
							<li>{t('removes.settings')}</li>
							{#if open}<li>{te('removal.open', { accounts: open })}</li>{/if}
							{#if preview.bookings.length}<li>{te('removal.bookings', { count: preview.bookings.length })}</li>{/if}
						</ul>
					</section>
					<div class="space-y-2">
						<p>{t('abandon.cleanup')}</p>
						<CommandBlock command={preview.cleanup_command} label={t('abandon.command')} />
					</div>
				{/if}
				{#if preview.can_abandon}
					<label class="flex min-h-11 items-center gap-2 text-ink-0">
						<input type="checkbox" class="shrink-0 accent-accent" bind:checked={force} disabled={sending} onchange={() => { name = ''; }} />
						{te('removal.force')}
					</label>
				{/if}
				<ConfirmTextField id={`${id}-name`} expected={target.name} bind:value={name} disabled={sending} />
			{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { resident = null; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!valid || sending} ariaBusy={sending} onclick={() => void send()}>{abandons ? t('abandon.submit') : t('action.disconnect')}</Button>
		{/snippet}
	</FormModal>
{/if}
