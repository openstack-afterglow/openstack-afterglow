<script lang="ts">
	import GpuBookingQuotaSummary from './GpuBookingQuotaSummary.svelte';
	import type { BookingQuotaUsage } from '$lib/types/gpuReservation';
	import { gpuLabel, gpuModelAt, residentCan } from '$lib/utils/residentGpu';
	import GpuSpec from './GpuSpec.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Card, Field, Modal, SelectInput, TextareaInput, TextInput } from '$lib/components/ui';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as powerText } from '$lib/i18n/ns/gpu-resident';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth, canWrite } from '$lib/stores/auth';
	import type { GpuReservation, GpuSshKey, ResidentInstance } from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { nextQuarterHour,
		HOUR_MS, MAX_HORIZON_MS, MAX_RESERVATION_MS, ceilQuarterHour, floorQuarterHour, isValidSshPublicKey, sshPort, onQuarterHour, quarterHourInvalid, snapLocalQuarterHour,
		residentMutationLevel, residentWindowConflict, type ReservationSelection,
	} from '$lib/utils/gpuReservationWindow';
	import { fromLocalDateTime, toLocalDateTime } from '$lib/utils/instanceUsage';
	import { bookingGpuLabels, gpuIndexes, residentIpSuffix } from '$lib/utils/gpuTimeline';
	import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
	import { isValidGithubUsername } from '$lib/utils/instanceCreate';
	import GpuAccessPanel from './GpuAccessPanel.svelte';
	import CommandBlock from './CommandBlock.svelte';
	import GpuGithubKeys from './GpuGithubKeys.svelte';
	import ResidentVolumeLoans from './ResidentVolumeLoans.svelte';
	import { registerGpuSshKey } from './gpuSshKeys';
	import { readGpuKeyChoice, rememberGpuKeyChoice } from './gpuKeyMemory';

	interface Props {
		quota?: BookingQuotaUsage | null;
		residents: ResidentInstance[];
		reservations: GpuReservation[];
		keypairs: Keypair[];
		registeredKeys: GpuSshKey[];
		onopenkeys: () => void;
		onkeyregistered: (key: GpuSshKey) => void;
		editing: GpuReservation | null;
		draft?: ReservationSelection & { residentId?: string };
		loading: boolean;
		now: number;
		leadMinutes?: number;
		timezone: string;
		statusLabel: (status: string) => string;
		onsaved: () => void | Promise<void>;
		/** Resident instances that this person can only reach through the VPN. */
		vpnResidents?: readonly string[];
		onopenvpn?: () => void;
		onextended?: () => void | Promise<void>;
		extending?: boolean;
		/** Which model each GPU of an instance is, as far as the instance says so. */
		gpuModels?: (residentId: string) => Record<number, string> | undefined;
		oncancel: () => void;
	}

	let { quota = null, residents, reservations, keypairs, registeredKeys, onopenkeys, onkeyregistered, editing, draft, loading, now, leadMinutes = 30, timezone, statusLabel, onsaved, oncancel, vpnResidents = [], onopenvpn, onextended, extending = false, gpuModels }: Props = $props();

	// The parent mounts a fresh dialog per selection; refreshes must not overwrite its draft or revision.
	const initial = untrack(() => ({
		revision: editing?.revision,
		residentId: editing?.resident_id ?? draft?.residentId ?? residents.find((row) => row.status !== 'removing')?.resident_id ?? '',
		start: editing?.starts_at ?? (draft ? new Date(draft.start).toISOString() : ''),
		note: editing?.note ?? '',
		end: editing?.ends_at ?? (draft ? new Date(draft.end).toISOString() : ''),
	}));
	let residentId = $state(initial.residentId);
	const needsLead = (row?: ResidentInstance) => row?.power?.mode === 'on_demand';
	let automaticWindow = $state(untrack(() => !editing && draft?.defaultWindow === true));
	let gpuSelection = $state<number[] | null>(untrack(() => editing ? editing.gpu_indices ?? null : draft?.gpuIndices ?? null));
	let startsLocal = $state(toLocalDateTime(initial.start));
	let endsLocal = $state(toLocalDateTime(initial.end));
	let note = $state(initial.note);
	const remembered = readGpuKeyChoice($auth.userId);
	let chosenKeySource = $state<'mine' | 'paste' | 'github' | null>(untrack(() => editing?.ssh_access?.method === 'github' ? 'github' : remembered?.source ?? null));
	// Editing a booking of a GitHub account keeps that account unless another key is picked.
	let githubUsername = $state(untrack(() => editing?.ssh_access?.github_login ?? remembered?.githubUsername ?? ''));
	// One list for both kinds: OpenStack key pairs are linked automatically, extra keys come from My SSH keys.
	let selectedKey = $state<string | null>(remembered?.key ?? null);
	let savePastedKey = $state(true);
	let publicKey = $state('');
	let publicKeyError = $state('');
	let error = $state('');
	let saving = $state(false);
	let confirming = $state<'cancel' | 'finish' | null>(null);
	let destroyed = false;
	onDestroy(() => { destroyed = true; });

	const titleId = $props.id();
	const durations = [0.25, 0.5, 1, 6, 24, 48].filter((hours) => hours * HOUR_MS <= MAX_RESERVATION_MS);
	const hasReadyLane = $derived(residents.some((row) => row.status !== 'removing'));
	const level = $derived(editing ? residentMutationLevel(editing, now) : 0);
	const editable = $derived($canWrite && level === 0);
	const bookerName = $derived(!editing || editing.can_manage ? ($auth.username ?? '') : (editing.booked_by ?? ''));
	// An extension moves the end of a running booking while this dialog stays open.
	$effect(() => { if (editing && !editable) endsLocal = toLocalDateTime(editing.ends_at); });
	const attachable = $derived(Boolean(editing?.can_manage && editing.resident_id && ['active', 'scheduled', 'starting'].includes(editing.status) && Date.parse(editing.ends_at) > now));
	/** Copies a folder over the same SSH connection; `~` stays for the server to expand. */
	const copyCommand = $derived.by(() => {
		const access = editing?.access;
		if (!access?.command || !access.host) return null;
		const port = sshPort(access.command);
		return `rsync -avP${port === '22' ? '' : ` -e 'ssh -p ${port}'`} ./data/ ${access.user}@${access.host}:data/`;
	});
	const finishable = $derived($canWrite && level === 1);
	const start = $derived(Date.parse(fromLocalDateTime(startsLocal) ?? ''));
	const end = $derived(Date.parse(fromLocalDateTime(endsLocal) ?? ''));
	const chosen = $derived(residents.find((row) => row.resident_id === residentId));
	const startUnchanged = $derived(Boolean(editing && Date.parse(editing.starts_at) === start));
	const earliestStart = $derived(needsLead(chosen) && !startUnchanged ? Math.ceil((now + leadMinutes * 60_000) / 60_000) * 60_000 : now);
	const minStart = $derived(ceilQuarterHour(earliestStart));
	// An older booking off the grid must not be refused by the browser while its time stays as it is.
	const startStep = $derived(startUnchanged && !onQuarterHour(start) ? 'any' : 900);
	const endStep = $derived(Boolean(editing && Date.parse(editing.ends_at) === end) && !onQuarterHour(end) ? 'any' : 900);
	const candidateWindows = $derived(new Map(residents.flatMap((row) => {
		if (row.status === 'removing' || periodError(now)) return [];
		const from = automaticWindow && row.resident_id !== residentId ? defaultStart(row) : start;
		const to = from + (end - start);
		const perGpu = row.gpu_count > 1 && residentCan(row, 'gpu_selection');
		const free = perGpu ? gpuIndexes(row.gpu_count).filter(index => !residentWindowConflict(reservations, row.resident_id, from, to, undefined, [index])) : [];
		return (perGpu ? free.length > 0 : !residentWindowConflict(reservations, row.resident_id, from, to))
			? [[row.resident_id, free] as const] : [];
	})));
	const lanes = $derived(residents.filter(row => row.status !== 'removing' &&
		(candidateWindows.has(row.resident_id) || periodError(now) || row.resident_id === residentId)));
	const laneAvailable = $derived(Boolean(editing || candidateWindows.has(residentId)));

	function defaultStart(row?: ResidentInstance) {
		const from = Date.parse(initial.start);
		const earliest = now + leadMinutes * 60_000;
		return needsLead(row) && from < earliest ? nextQuarterHour(earliest).getTime() : from;
	}

	/** Adjust suggested times only, preserving the duration and any explicit calendar selection. */
	function applyDefault(row?: ResidentInstance) {
		if (!automaticWindow) return;
		const duration = Date.parse(fromLocalDateTime(endsLocal) ?? '') - Date.parse(fromLocalDateTime(startsLocal) ?? '');
		const from = defaultStart(row);
		if (!(duration > 0) || !Number.isFinite(from)) return;
		startsLocal = toLocalDateTime(new Date(from).toISOString());
		endsLocal = toLocalDateTime(new Date(from + duration).toISOString());
	}
	untrack(() => applyDefault(residents.find(row => row.resident_id === initial.residentId)));
	const gpuCount = $derived(chosen && !residentCan(chosen, 'gpu_selection') ? 1 : editing?.gpu_count ?? chosen?.gpu_count ?? 1);
	const choices = $derived(editing ? gpuIndexes(gpuCount) : candidateWindows.get(residentId) ?? []);
	/** Only a machine with different GPUs needs the model beside each number. */
	function modelOf(index: number): string {
		if (!chosen?.gpus || chosen.gpus.length < 2) return '';
		const model = gpuModelAt(chosen, index, gpuModels?.(chosen.resident_id));
		return model ? ` · ${model}` : '';
	}
	const indices = $derived(gpuSelection?.filter(index => choices.includes(index)) ?? choices);
	$effect(() => {
		if (!editing && residentId && !laneAvailable && !periodError(now) && !leadError(now)) {
			residentId = '';
			gpuSelection = null;
		}
	});
	const blocked = $derived(loading || saving);
	const endMax = $derived(Number.isFinite(start) ? toLocalDateTime(new Date(floorQuarterHour(start + MAX_RESERVATION_MS)).toISOString()) : undefined);
	const endMin = $derived(Number.isFinite(start) ? toLocalDateTime(new Date(ceilQuarterHour(start + 1)).toISOString()) : undefined);
	const validationKey = $derived(windowError(now));
	const keyChoices = $derived([
		...keypairs.map((row) => `kp:${row.name}`),
		...registeredKeys.map((key) => `reg:${key.key_id}`),
	]);
	const keySource = $derived(chosenKeySource === 'github' || chosenKeySource === 'paste' ? chosenKeySource : keyChoices.length ? 'mine' : 'paste');
	const myKey = $derived(selectedKey !== null && keyChoices.includes(selectedKey) ? selectedKey : (keyChoices[0] ?? ''));
	const cleanNote = $derived(note.trim());
	const noteInvalid = $derived(/[\u0000-\u001f\u007f]/.test(cleanNote));
	const canSubmit = $derived(editable && !blocked && !confirming && laneAvailable && !validationKey && !noteInvalid
		&& (keySource === 'mine' ? Boolean(myKey) : keySource === 'github' ? isValidGithubUsername(githubUsername) : Boolean(publicKey.trim())));
	let lastCreate: { body: string; id: string } | undefined;

	$effect(() => {
		publicKey;
		publicKeyError = '';
	});

	function periodError(at: number) {
		if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return 'reserve.endAfterStart';
		if (end - start > MAX_RESERVATION_MS) return 'reserve.maxDuration';
		if (start < Math.floor(at / 60_000) * 60_000) return 'error.gpu_reservation_start_must_be_future';
		if (start > at + MAX_HORIZON_MS) return 'error.gpu_reservation_start_too_far';
		if (quarterHourInvalid(start, end, editing)) return 'error.gpu_reservation_time_step_invalid';
		return null;
	}

	function leadError(at: number) {
		return needsLead(chosen) && !startUnchanged && start < at + leadMinutes * 60_000
			? 'error.gpu_reservation_start_too_soon' : null;
	}

	function windowError(at: number) {
		const invalid = periodError(at) ?? leadError(at);
		if (invalid || !laneAvailable) return invalid;
		if (gpuCount > 1 && !indices.length) return 'error.gpu_resident_gpu_indices_invalid';
		const conflict = residentWindowConflict(reservations, residentId, start, end, editing?.reservation_id, gpuCount > 1 ? indices : null);
		return conflict ? `error.${conflict}` as const : null;
	}

	function toggleGpu(index: number, checked: boolean): void {
		gpuSelection = checked ? [...indices, index].sort((a, b) => a - b) : indices.filter((gpu) => gpu !== index);
	}

	function quickDuration(hour: number): void {
		if (Number.isFinite(start)) endsLocal = toLocalDateTime(new Date(start + hour * HOUR_MS).toISOString());
	}

	function reservationId(): string {
		if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
		// randomUUID is secure-context-only; getRandomValues is also available on HTTP.
		const bytes = crypto.getRandomValues(new Uint8Array(16));
		bytes[6] = (bytes[6] & 15) | 64;
		bytes[8] = (bytes[8] & 63) | 128;
		const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
		return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
	}

	async function mutate(run: (token: string, projectId: string) => Promise<unknown>): Promise<void> {
		const { token, projectId, userId } = $auth;
		if (!token || !projectId || blocked || !$canWrite) return;
		saving = true;
		error = '';
		try {
			await run(token, projectId);
			if (!destroyed && $auth.userId === userId && $auth.projectId === projectId) await onsaved();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.generic'));
		} finally {
			confirming = null;
			saving = false;
		}
	}

	function submit(event: SubmitEvent): void {
		event.preventDefault();
		if (!canSubmit || (editing && residentMutationLevel(editing, Date.now()) !== 0)) return;
		const invalid = windowError(Date.now());
		if (invalid === 'error.gpu_reservation_start_too_soon') { error = powerText('power.lead', { minutes: leadMinutes }); return; }
		if (invalid) {
			error = t(invalid, { hours: MAX_RESERVATION_MS / HOUR_MS });
			return;
		}
		if (keySource === 'paste' && !isValidSshPublicKey(publicKey)) {
			publicKeyError = t('reserve.publicKeyInvalid');
			document.getElementById('gpu-resident-public-key')?.focus();
			return;
		}
		const window = { starts_at: new Date(start).toISOString(), ends_at: new Date(end).toISOString(), note: cleanNote || null, ...(gpuCount > 1 ? { gpu_indices: indices } : {}) };
		const source = keySource;
		const registerPasted = source === 'paste' && savePastedKey;
		const pasted = source === 'paste' ? publicKey.trim() : '';
		const row = editing;
		const lane = residentId;
		const userId = $auth.userId;
		const chosen = source === 'mine' ? myKey : undefined;
		const account = source === 'github' ? githubUsername.trim() : undefined;
		const key = source === 'github' ? { github_username: githubUsername.trim() }
			: source === 'paste' ? { ssh_public_key: pasted }
			: myKey.startsWith('kp:') ? { key_name: myKey.slice(3) } : { key_id: myKey.slice(4) };
		void mutate(async (token, projectId) => {
			let bookingKey = key;
			let used: Parameters<typeof rememberGpuKeyChoice>[1] = { source, key: chosen, githubUsername: account };
			if (registerPasted) {
				const registered = await registerGpuSshKey(pasted, token, projectId);
				if (destroyed || $auth.userId !== userId || $auth.projectId !== projectId) return;
				onkeyregistered(registered);
				if (!$canWrite || !$auth.token) throw new ApiError(403, 'gpu_reservation_project_write_required');
				token = $auth.token;
				bookingKey = { key_id: registered.key_id };
				// A saved pasted key is one of "my keys" from now on.
				used = { source: 'mine', key: `reg:${registered.key_id}` };
			}
			await apiMut(t('reserve.title'), () => withLocalizedReservationErrors(() => {
				if (row) return api.put(
					`/api/v1/gpu-reservations/resident/${row.reservation_id}`,
					{ revision: initial.revision, ...window, ...bookingKey },
					token,
					projectId,
				);
				const body = { resident_id: lane, ...window, ...bookingKey };
				const fingerprint = JSON.stringify(body);
				if (lastCreate?.body !== fingerprint) lastCreate = { body: fingerprint, id: reservationId() };
				const id = lastCreate.id;
				return api.post('/api/v1/gpu-reservations/resident', { reservation_id: id, ...body }, token, projectId, { idempotencyKey: id })
					.then(() => gpuOperations.track({ id, kind: 'booking', residentId: lane, startsAt: window.starts_at, name: residents.find((entry) => entry.resident_id === lane)?.name ?? '' }));
			}), { successMessage: t('reserve.done') });
			rememberGpuKeyChoice(userId, used);
		});
	}

	function updateStatus(action: 'cancel' | 'finish'): void {
		const row = editing;
		if (!row || residentMutationLevel(row, Date.now()) !== (action === 'cancel' ? 0 : 1)) return;
		void mutate((token, projectId) => apiMut(action === 'finish' ? t('reserve.finishNow') : t('reserve.cancelBooking'),
			() => withLocalizedReservationErrors(() => api.post(
				`/api/v1/gpu-reservations/${row.reservation_id}/${action}`, {}, token, projectId,
			))));
	}
</script>

<Modal open={true} mobileFullscreen onClose={oncancel} dismissible={!saving} labelledBy={titleId}>
	<Card surface="modal" padding="md" class="resident-booking-sheet w-[min(33rem,calc(100vw_-_2rem))]">
		<h2 id={titleId} class="text-lg font-semibold text-ink-0">{editing ? t('reserve.editTitle') : t('reserve.title')}</h2>
		<p class="mt-1 text-sm text-ink-2">{ti('gpuReservation.timezone', { zone: timezone })}</p>
		<form class="mt-4 space-y-3" data-tour="gpu-booking-form" aria-busy={saving} onsubmit={submit}>
			{#if !editing}<GpuBookingQuotaSummary {quota} detail />{/if}
			{#if !editing && !hasReadyLane && !loading}<Alert tone="warning">{t('reserve.noLanes')}</Alert>{/if}
			{#if bookerName}
				<Field label={t('reserve.username')} for="gpu-resident-username">
					<input id="gpu-resident-username" type="text" class="booking-time" value={bookerName} readonly />
				</Field>
			{/if}
			<div class="grid gap-4 sm:grid-cols-2">
				<Field label={t('reserve.start')} for="gpu-resident-start" required={editable}>
					<input id="gpu-resident-start" type="datetime-local" bind:value={startsLocal} oninput={() => { automaticWindow = false; }} class="booking-time"
						step={startStep} onblur={() => { if (startStep !== 'any') startsLocal = snapLocalQuarterHour(startsLocal); }}
						min={toLocalDateTime(new Date(minStart).toISOString())} max={toLocalDateTime(new Date(floorQuarterHour(now + MAX_HORIZON_MS)).toISOString())}
						aria-describedby={editable && validationKey ? 'gpu-resident-window-error' : undefined} disabled={!editable || blocked} />
				</Field>
				<Field label={t('reserve.end')} for="gpu-resident-end" required={editable}>
					<input id="gpu-resident-end" type="datetime-local" bind:value={endsLocal} oninput={() => { automaticWindow = false; }} class="booking-time"
						step={endStep} onblur={() => { if (endStep !== 'any') endsLocal = snapLocalQuarterHour(endsLocal); }}
						min={endMin} max={endMax}
						aria-describedby={editable && validationKey ? 'gpu-resident-window-error' : undefined} disabled={!editable || blocked} />
				</Field>
			</div>
			{#if editable}
				<div class="flex flex-wrap gap-2" role="group" aria-label={t('reserve.quickDuration')}>
					<span class="self-center text-sm text-ink-2">{t('reserve.quickDuration')}:</span>
					{#each durations as hours (hours)}
						<Button variant="secondary" size="sm" disabled={blocked || !Number.isFinite(start)} onclick={() => quickDuration(hours)}>{hours === 24 ? t('reserve.day') : hours === 48 ? t('reserve.maxDays') : hours < 1 ? t('reserve.minutes', { minutes: hours * 60 }) : t('reserve.hours', { hours })}</Button>
					{/each}
				</div>
				{#if validationKey}<p id="gpu-resident-window-error" role="alert" class="text-sm text-state-danger-text">{validationKey === 'error.gpu_reservation_start_too_soon' ? powerText('power.lead', { minutes: leadMinutes }) : t(validationKey, { hours: MAX_RESERVATION_MS / HOUR_MS })}</p>{/if}
			{/if}
			<Field label={t('reserve.lane')} for="gpu-resident-lane" required={editable && !editing}>
				<SelectInput id="gpu-resident-lane" name="resident_id" bind:value={residentId} onchange={(event) => { gpuSelection = null; applyDefault(residents.find(row => row.resident_id === (event.currentTarget as HTMLSelectElement).value)); }} required disabled={!editable || blocked || Boolean(editing)}>
					{#if !editing}<option value="">{t('reserve.selectLane')}</option>
					{:else if !chosen}<option value={residentId}>{residentId}</option>{/if}
					{#each (editing ? residents : lanes) as resident (resident.resident_id)}
						{#if resident.status !== 'removing' || resident.resident_id === residentId}
							{@const suffix = residentIpSuffix(resident.floating_ip)}
							<option value={resident.resident_id}>{resident.name}{suffix ? ` (${suffix})` : ''} · {gpuLabel(resident)}</option>
						{/if}
					{/each}
				</SelectInput>
			</Field>
			{#if !editing && !loading && !periodError(now) && !candidateWindows.size}<Alert tone="warning">{t('timeline.noBookableWindow')}</Alert>{/if}
			{#if chosen && laneAvailable}
				{#if !editing || editable}
					<p class="min-w-0 text-sm font-medium [overflow-wrap:anywhere]">{chosen.name}</p>
					<GpuSpec row={chosen} />
				{/if}
				{#if chosen.architecture === 'arm64'}<Alert tone="warning">{te('hardware.armWarning')}</Alert>{/if}
			{/if}
			{#if gpuCount > 1 && laneAvailable}
				{#if editable}
					<fieldset disabled={blocked}>
						<legend class="text-sm font-medium text-ink-1">{t('reserve.resource')}</legend>
						<div class="booking-gpus flex flex-wrap gap-x-4">
							{#each choices as index (index)}
								<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" checked={indices.includes(index)} onchange={(event) => toggleGpu(index, event.currentTarget.checked)} /><span class="min-w-0 break-words">GPU {index}{modelOf(index)}</span></label>
							{/each}
						</div>
					</fieldset>
				{:else if editing}
					<p class="text-sm text-ink-1">{bookingGpuLabels(editing)}</p>
				{/if}
				<p class="text-xs text-ink-2">{t('reserve.gpuAdvisory')}</p>
			{/if}

			<Field label={t('reserve.note')} for="gpu-resident-note" error={noteInvalid ? t('reserve.noteInvalid') : undefined}>
				<TextInput id="gpu-resident-note" bind:value={note} maxlength={120} disabled={!editable || blocked}
					ariaInvalid={noteInvalid} placeholder={editable ? t('reserve.notePlaceholder') : undefined} />
			</Field>
			{#if editable}
				<fieldset class="space-y-2" disabled={blocked}>
					<legend class="text-sm font-medium text-ink-1">{t('reserve.keySource')}</legend>
					<div class="flex flex-wrap gap-x-4">
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-resident-key-source" checked={keySource === 'mine'} onchange={() => (chosenKeySource = 'mine')} />{t('keys.title')}</label>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-resident-key-source" checked={keySource === 'paste'} onchange={() => (chosenKeySource = 'paste')} />{t('reserve.pastedKey')}</label>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name="gpu-resident-key-source" checked={keySource === 'github'} onchange={() => (chosenKeySource = 'github')} />{ti('gpuReservation.github')}</label>
					</div>
					{#if keySource === 'mine'}
						<Field label={t('reserve.sshKeyField')} for="gpu-resident-key-id" required help={keypairs.length ? t('reserve.keypairLinked') : undefined}>
							<SelectInput id="gpu-resident-key-id" name="ssh_key" value={myKey}
								onchange={(event) => (selectedKey = (event.currentTarget as HTMLSelectElement).value)} required disabled={!keyChoices.length}>
								{#if !keyChoices.length}<option value="">{t('keys.empty')}</option>{/if}
								{#if keypairs.length}
									<optgroup label={t('keys.openstackTitle')}>
										{#each keypairs as keypair (keypair.name)}<option value={`kp:${keypair.name}`}>{keypair.name}</option>{/each}
									</optgroup>
								{/if}
								{#if registeredKeys.length}
									<optgroup label={t('keys.publicTitle')}>
										{#each registeredKeys as key (key.key_id)}
											<option value={`reg:${key.key_id}`}>{key.comment ? `${key.comment} · ` : ''}{key.key_type} {key.fingerprint}</option>
										{/each}
									</optgroup>
								{/if}
							</SelectInput>
						</Field>
					{:else if keySource === 'github'}
						<GpuGithubKeys id="gpu-resident-github" bind:username={githubUsername} disabled={blocked} />
					{:else}
						<Field label={t('reserve.publicKey')} for="gpu-resident-public-key" required help={t('reserve.publicKeyHint')} error={publicKeyError}>
							<TextareaInput id="gpu-resident-public-key" bind:value={publicKey} rows={3} maxlength={1400} required ariaInvalid={Boolean(publicKeyError)} />
						</Field>
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={savePastedKey} />{t('keys.savePasted')}</label>
					{/if}
				</fieldset>
				<div class="flex flex-wrap items-center justify-between gap-2">
					<p class="flex-1 text-xs text-ink-2">{t('reserve.noOverlap')} {t('reserve.noteVisibility')} {t('reserve.accountNote')} {t('reserve.residentRules')}</p>
					<Button variant="subtle" size="sm" disabled={saving} onclick={onopenkeys}>{t('keys.manage')}</Button>
				</div>
			{:else}
				<p class="text-sm text-ink-2">{t(finishable ? 'reserve.finishOnly' : 'reserve.readOnly')}</p>
			{/if}
			{#if editing?.can_manage}
				<GpuAccessPanel reservation={editing} onopenvpn={editing.resident_id && vpnResidents.includes(editing.resident_id) ? onopenvpn : undefined} {statusLabel} {now} onopenkeys={editable ? undefined : onopenkeys} {onextended} {extending} embedded />
				{#if attachable && $auth.token && $auth.projectId}
					{#if chosen && !residentCan(chosen, 'volumes')}
						<section class="space-y-2" aria-label={powerText('loans.open')}>
							<Alert tone="info">{powerText('loans.external')}</Alert>
							{#if copyCommand}<CommandBlock command={copyCommand} label={powerText('loans.externalCommand')} />{/if}
						</section>
					{:else if chosen}
						<ResidentVolumeLoans embedded waiting={Date.parse(editing.starts_at) > now} residentId={chosen.resident_id} token={$auth.token} projectId={$auth.projectId}
							instanceProjectId={chosen.project_id} projects={$auth.availableProjects} />
					{/if}
				{/if}
			{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if confirming}
				<Alert tone="warning">{t(confirming === 'cancel' ? 'reserve.confirmCancel' : 'reserve.confirmFinish')}</Alert>
			{/if}
			<div class="booking-actions flex flex-wrap justify-end gap-2">
				{#if confirming && (confirming === 'finish' ? finishable : editable)}
					<Button variant="secondary" disabled={saving} onclick={() => (confirming = null)}>{tc('actions.cancel')}</Button>
					<Button variant="danger" disabled={blocked} ariaBusy={saving} onclick={() => confirming && updateStatus(confirming)}>{tc('actions.confirm')}</Button>
				{:else}
					{#if finishable || (editable && editing)}
						<Button variant="danger-outline" disabled={blocked} onclick={() => (confirming = finishable ? 'finish' : 'cancel')}>{t(finishable ? 'reserve.finishNow' : 'reserve.cancelBooking')}</Button>
					{/if}
					<span data-tour="gpu-booking-cancel"><Button variant="secondary" disabled={saving} onclick={oncancel}>{editable ? tc('actions.cancel') : t('access.close')}</Button></span>
					{#if editable}<span data-tour="gpu-booking-submit"><Button type="submit" disabled={!canSubmit} ariaBusy={saving}>{t('reserve.save')}</Button></span>{/if}
				{/if}
			</div>
		</form>
	</Card>
</Modal>

<style>
	.booking-time {
		width: 100%;
		min-width: 0;
		min-height: var(--control-touch-height);
		padding: 0.375rem 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-input);
		color: var(--color-ink-0);
		font-size: var(--type-body);
	}
	.booking-time:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	.booking-time:disabled {
		background: var(--color-surface-input-disabled);
		border-color: var(--color-line);
	}
	@media (width < 48rem) {
		:global(.resident-booking-sheet.card) {
			--sheet-padding: 1rem;
			width: 100%;
			min-height: 100%;
			padding: max(var(--sheet-padding), env(safe-area-inset-top)) var(--sheet-padding) 0;
			overflow: visible;
			border: 0;
			border-radius: 0;
			display: flex;
			flex-direction: column;
		}
		:global(.resident-booking-sheet) form { flex: 1; display: flex; flex-direction: column; min-width: 0; }
		:global(.resident-booking-sheet) form :global(button),
		:global(.resident-booking-sheet) form :global(select),
		:global(.resident-booking-sheet) form :global(input:not([type=checkbox], [type=radio])) { min-height: var(--control-touch-height); }
		.booking-gpus { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 0.625rem; }
		.booking-gpus label { cursor: pointer; line-height: 1.2; }
		.booking-gpus input { flex: none; }
		.booking-actions {
			position: sticky;
			bottom: 0;
			z-index: 2;
			margin: auto calc(-1 * var(--sheet-padding)) 0;
			padding: 0.625rem var(--sheet-padding) max(0.625rem, env(safe-area-inset-bottom));
			border-top: 1px solid var(--color-line);
			background: var(--color-surface-raised);
		}
	}
</style>
