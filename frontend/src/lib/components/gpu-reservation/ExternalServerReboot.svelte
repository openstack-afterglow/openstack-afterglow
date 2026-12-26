<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Card, FormModal, Pill } from '$lib/components/ui';
	import ConfirmTextField from '$lib/components/ui/ConfirmTextField.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';

	/** Mount it for managers of the domain only. Allowing restarts needs the name; forbidding them is immediate. */
	let { residentId, name, allowed, token, projectId, onchanged }: {
		residentId: string;
		name: string;
		allowed: boolean;
		token: string;
		projectId: string;
		onchanged: () => void;
	} = $props();
	const id = $props.id();
	let confirming = $state(false);
	let typed = $state('');
	let sending = $state(false);
	let error = $state('');

	async function save(next: boolean): Promise<void> {
		if (sending || (next && typed !== name)) return;
		sending = true;
		error = '';
		try {
			await apiMut(t('reboot.title'), () => withLocalizedReservationErrors(() => api.put(
				`${EXTERNAL_SERVERS}/${encodeURIComponent(residentId)}/reboot-setting`,
				next ? { allowed: true, confirmation: typed } : { allowed: false }, token, projectId,
			)), { successMessage: t('reboot.saved', { name }) });
			confirming = false;
			onchanged();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.other'));
		} finally {
			sending = false;
		}
	}
</script>

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0 flex-1 space-y-1">
				<div class="flex flex-wrap items-center gap-2">
					<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('reboot.title')}</h2>
					<Pill tone={allowed ? 'warning' : 'success'}>{allowed ? t('reboot.stateOn') : t('reboot.off')}</Pill>
				</div>
				<p class="text-sm text-ink-2">{allowed ? t('reboot.onHelp') : t('reboot.offHelp')}</p>
			</div>
			{#if allowed}
				<Button variant="secondary" disabled={sending} ariaBusy={sending} onclick={() => void save(false)}>{t('reboot.off')}</Button>
			{:else}
				<Button variant="danger-outline" disabled={sending} onclick={() => { typed = ''; error = ''; confirming = true; }}>{t('reboot.allow')}</Button>
			{/if}
		</div>
		{#if error && !confirming}<div class="mt-3"><Alert tone="danger">{error}</Alert></div>{/if}
	</Card>
</section>

{#if confirming}
	<FormModal open title={t('reboot.allowTitle', { name })} submitting={sending} onClose={() => { confirming = false; error = ''; }}>
		<div class="space-y-4 text-sm text-ink-1">
			<Alert tone="warning">{t('reboot.onHelp')}</Alert>
			<ConfirmTextField id={`${id}-name`} expected={name} bind:value={typed} disabled={sending} help={t('reboot.confirm')} />
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { confirming = false; error = ''; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={typed !== name || sending} onclick={() => void save(true)}>{t('reboot.allow')}</Button>
		{/snippet}
	</FormModal>
{/if}
