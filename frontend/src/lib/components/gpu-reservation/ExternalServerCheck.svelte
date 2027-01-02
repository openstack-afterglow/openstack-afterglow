<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
	import type { ExternalServerFacts } from '$lib/types/gpuReservation';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';

	let { residentId, token, projectId, onchanged }: { residentId: string; token: string; projectId: string; onchanged: () => void } = $props();
	let working = $state(false);
	let error = $state('');
	let warnings = $state.raw<ExternalServerFacts['warnings'] | null>(null);

	async function check(): Promise<void> {
		if (working) return;
		working = true;
		error = '';
		warnings = null;
		try {
			const answer = await api.post<Pick<ExternalServerFacts, 'warnings'>>(`${EXTERNAL_SERVERS}/${encodeURIComponent(residentId)}/check`, {}, token, projectId);
			warnings = answer.warnings;
			if (!answer.warnings.length) onchanged();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.other'));
		} finally {
			working = false;
		}
	}
</script>

<div class="space-y-3" role="status">
	<Button variant="secondary" disabled={working} ariaBusy={working} onclick={() => void check()}>{t('recheck')}</Button>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	{#if warnings}
		<Alert tone={warnings.length ? 'warning' : 'success'}>
			<p>{t('rechecked')}</p>
			{#each warnings as warning (warning)}<p class="mt-1">{t(`warning.${warning}`)}</p>{/each}
		</Alert>
	{/if}
</div>
