<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Card, FormModal, Pill } from '$lib/components/ui';
	import ConfirmTextField from '$lib/components/ui/ConfirmTextField.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';

	/** Mount it for managers of the domain only. Allowing restarts also needs the exact server name. */
	let { residentId, name, allowed, token, projectId, onchanged }: {
		residentId: string;
		name: string;
		allowed: boolean;
		token: string;
		projectId: string;
		onchanged: (allowed: boolean) => void;
	} = $props();
	const id = $props.id();
	let confirming = $state<boolean | null>(null);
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
			confirming = null;
			onchanged(next);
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
			<Button variant={allowed ? 'secondary' : 'danger-outline'} disabled={sending} ariaBusy={sending}
				onclick={() => { typed = ''; error = ''; confirming = !allowed; }}>{t(allowed ? 'reboot.off' : 'reboot.allow')}</Button>
		</div>
	</Card>
</section>

{#if confirming !== null}
	{@const next = confirming}
	<FormModal open title={t(next ? 'reboot.allowTitle' : 'reboot.forbidTitle', { name })} submitting={sending}
		onClose={() => { confirming = null; error = ''; }}>
		<div class="space-y-4 text-sm text-ink-1">
			<Alert tone="warning">{t(next ? 'reboot.onHelp' : 'reboot.offHelp')}</Alert>
			<p>{t('reboot.policyOnly')}</p>
			{#if next}<ConfirmTextField id={`${id}-name`} expected={name} bind:value={typed} disabled={sending} help={t('reboot.confirm')} />{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { confirming = null; error = ''; }}>{tc('actions.cancel')}</Button>
			<Button variant={next ? 'danger' : 'primary'} disabled={(next && typed !== name) || sending} onclick={() => void save(next)}>{t(next ? 'reboot.allow' : 'reboot.off')}</Button>
		{/snippet}
	</FormModal>
{/if}
