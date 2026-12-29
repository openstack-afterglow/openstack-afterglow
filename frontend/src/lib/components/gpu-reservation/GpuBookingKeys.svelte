<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, canWrite } from '$lib/stores/auth';
	import type { GpuReservation, GpuSshKey, ReservationSshAccess } from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import { reservationErrorCodeText, reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { isValidSshPublicKey } from '$lib/utils/gpuReservationWindow';
	import { isValidGithubUsername } from '$lib/utils/instanceCreate';
	import GpuKeyPicker from './GpuKeyPicker.svelte';
	import { keyOptions, keyReference, registerGpuSshKey, type GpuKeySource } from './gpuSshKeys';

	/** The keys of the caller's own booking, and a way to add one without being able to log in. */
	let { reservation, keypairs, registeredKeys, now, onkeyregistered, onchanged }: {
		reservation: GpuReservation;
		keypairs: Keypair[];
		registeredKeys: GpuSshKey[];
		now: number;
		onkeyregistered?: (key: GpuSshKey) => void;
		onchanged?: () => void | Promise<void>;
	} = $props();

	const POLL_MS = 3000;
	const id = $props.id();
	const path = $derived(`/api/v1/gpu-reservations/${encodeURIComponent(reservation.reservation_id)}`);
	/** What the server said last; the reservation of the page may be older. */
	let answer = $state.raw<ReservationSshAccess | null>(null);
	let expanded = $state(false);
	let saving = $state(false);
	let refusal = $state('');
	let publicKeyError = $state('');
	let heading = $state<HTMLElement>();
	let chosenSource = $state<GpuKeySource | null>(null);
	let chosenOption = $state('');
	let githubUsername = $state('');
	let publicKey = $state('');
	let savePasted = $state(true);

	const access = $derived(answer ?? reservation.ssh_access ?? null);
	const update = $derived(access?.update ?? null);
	const waiting = $derived(update?.state === 'pending');
	const options = $derived(keyOptions(keypairs, registeredKeys));
	// The saved keys are often the ones that do not work, so pasting another one comes first.
	const source = $derived(chosenSource ?? 'paste');
	const option = $derived(options.includes(chosenOption) ? chosenOption : (options[0] ?? ''));
	const complete = $derived(source === 'mine' ? Boolean(option) : source === 'github' ? isValidGithubUsername(githubUsername) : Boolean(publicKey.trim()));
	const format = $derived(new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }));

	$effect(() => {
		publicKey;
		publicKeyError = '';
	});
	// The page read the booking again, which is newer than the last answer here.
	$effect(() => {
		reservation;
		untrack(() => { if (!saving) answer = null; });
	});
	$effect(() => {
		if (!waiting) return;
		const timer = setInterval(() => void check(), POLL_MS);
		return () => clearInterval(timer);
	});

	async function check(): Promise<void> {
		const { token, projectId } = $auth;
		if (!token || !projectId || saving) return;
		try {
			const row = await api.get<GpuReservation>(path, token, projectId, { refresh: true });
			if (!saving) answer = row.ssh_access ?? null;
		} catch {
			// The state shown stays the last one that is known; the next check follows.
		}
	}

	async function submit(): Promise<void> {
		const { token, projectId } = $auth;
		if (!token || !projectId || saving || !complete) return;
		const pasted = publicKey.trim();
		if (source === 'paste' && !isValidSshPublicKey(pasted)) {
			publicKeyError = t('reserve.publicKeyInvalid');
			document.getElementById(`${id}-public-key`)?.focus();
			return;
		}
		const body = source === 'github' ? { github_username: githubUsername.trim() } : source === 'mine' ? keyReference(option) : { ssh_public_key: pasted };
		const register = source === 'paste' && savePasted;
		saving = true;
		refusal = '';
		try {
			const row = await apiMut(t('bookingKeys.add'), () => withLocalizedReservationErrors(
				() => api.post<GpuReservation>(`${path}/keys`, body, token, projectId),
			), { successMessage: null });
			answer = row.ssh_access ?? null;
			expanded = false;
			publicKey = '';
			heading?.focus();
			// The booking has the key either way; the personal list is only for the next time.
			if (register) void registerGpuSshKey(pasted, token, projectId).then((key) => onkeyregistered?.(key), () => undefined);
			void onchanged?.();
		} catch (caught) {
			refusal = reservationErrorText(caught, t('error.generic'));
		} finally {
			saving = false;
		}
	}
</script>

<section aria-labelledby={`${id}-title`} class="min-w-0 space-y-2 border-t border-line pt-4" data-testid="booking-keys">
	<h3 id={`${id}-title`} bind:this={heading} tabindex="-1" class="font-semibold text-ink-0 focus:outline-none">{t('bookingKeys.title')}</h3>
	{#if access?.keys.length}
		<ul class="max-h-48 divide-y divide-line overflow-auto rounded-md border border-line px-3">
			{#each access.keys as key (key.fingerprint)}
				<li class="py-2 text-sm text-ink-1">
					<code class="break-all font-mono text-xs">{key.key_type} {key.fingerprint}</code>
					{#if key.added}<span class="block text-xs text-ink-2">{key.added.github_login ? `GitHub @${key.added.github_login} · ` : ''}{t('bookingKeys.added', { time: format.format(new Date(key.added.added_at)) })}</span>{/if}
				</li>
			{/each}
		</ul>
	{/if}
	<div aria-live="polite">
		{#if update?.state === 'scheduled'}
			<p class="text-sm text-ink-2">{t('bookingKeys.scheduled')}</p>
		{:else if update?.state === 'applied'}
			<p class="text-sm text-state-success-text">{t('bookingKeys.applied')}</p>
		{:else if update?.error_code}
			<Alert tone="warning">{t('bookingKeys.failed', { reason: reservationErrorCodeText(update.error_code) ?? '' }).replace('  ', ' ')}</Alert>
		{:else if waiting}
			<p class="text-sm text-ink-2">{t('bookingKeys.pending')}</p>
		{/if}
	</div>
	{#if $canWrite && Date.parse(reservation.ends_at) > now}
		{#if !expanded}
			<p class="text-sm text-ink-2">{t('bookingKeys.help')}</p>
			<Button variant="secondary" ariaExpanded={false} onclick={() => { refusal = ''; expanded = true; }}>{t('bookingKeys.add')}</Button>
		{:else}
			<div class="space-y-3 rounded-md border border-line p-3" aria-busy={saving}>
				<GpuKeyPicker {id} {keypairs} {registeredKeys} bind:source={() => source, (value) => (chosenSource = value)}
					bind:option={() => option, (value) => (chosenOption = value)} bind:githubUsername bind:publicKey bind:savePasted {publicKeyError} disabled={saving} required={false} />
				{#if refusal}<Alert tone="danger">{refusal}</Alert>{/if}
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="secondary" size="sm" disabled={saving} onclick={() => (expanded = false)}>{t('access.close')}</Button>
					<Button size="sm" disabled={saving || !complete} ariaBusy={saving} onclick={() => void submit()}>{t('bookingKeys.submit')}</Button>
				</div>
			</div>
		{/if}
	{/if}
</section>
