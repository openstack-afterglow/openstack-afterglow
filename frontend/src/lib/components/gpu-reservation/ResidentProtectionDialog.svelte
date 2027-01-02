<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, FormModal } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import type { ProtectionChoice, ProtectionOptions, ProtectionResult } from '$lib/types/residentProtection';
	import { reservationErrorCodeText, reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { choiceBody } from '$lib/utils/residentProtection';
	import ResidentProtectionFields from './ResidentProtectionFields.svelte';

	/** One policy for the boot disks of one or several existing instances. Mount it to open it. */
	let { residents, initial, window, token, projectId, projects = [], onclose, onsaved }: {
		residents: readonly { resident_id: string; name: string }[];
		initial: { snapshotDaily: number; backupWeekly: number };
		window: ProtectionOptions['window'];
		token: string;
		projectId: string;
		projects?: readonly { id: string; name: string }[];
		onclose: () => void;
		onsaved: () => void | Promise<void>;
	} = $props();
	let choice = $state<ProtectionChoice>(untrack(() => ({ ...initial, consent: false })));
	let ready = $state(false);
	let sending = $state(false);
	let error = $state('');
	let failed = $state.raw<ProtectionResult['results']>([]);
	const residentIds = $derived(residents.map(row => row.resident_id));

	async function save(): Promise<void> {
		if (!ready || sending) return;
		sending = true;
		error = '';
		failed = [];
		try {
			const { results } = await api.put<ProtectionResult>('/api/v1/gpu-reservations/resident-protection', {
				resident_ids: residentIds, ...choiceBody(choice), force: choice.consent, enabled: true,
			}, token, projectId);
			failed = results.filter(row => row.error_code);
			await onsaved();
			if (!failed.length) onclose();
		} catch (caught) {
			error = reservationErrorText(caught, tr('error.generic'));
		} finally {
			sending = false;
		}
	}
</script>

<FormModal open title={t('dialog.title')} submitting={sending} onClose={onclose}>
	<div class="space-y-4">
		<p class="break-words text-sm text-ink-1">{t('dialog.targets', { count: residents.length, names: residents.map(row => row.name).join(', ') })}</p>
		<ResidentProtectionFields bind:choice bind:ready {residentIds} {window} {token} {projectId} {projects} disabled={sending} />
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		{#if failed.length}
			<Alert tone="danger" title={t('dialog.notSaved')}>
				<ul class="space-y-1" role="list">
					{#each failed as row (row.resident_id)}
						<li class="break-words">{row.name}: {reservationErrorCodeText(row.error_code ?? '') ?? tr('error.generic')}</li>
					{/each}
				</ul>
			</Alert>
		{/if}
	</div>
	{#snippet actions()}
		<Button variant="secondary" disabled={sending} onclick={onclose}>{tc('actions.cancel')}</Button>
		<Button disabled={!ready || sending} onclick={() => void save()}>{t('dialog.save')}</Button>
	{/snippet}
</FormModal>
