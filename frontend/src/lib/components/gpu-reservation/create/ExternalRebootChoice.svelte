<script lang="ts">
	import { Alert } from '$lib/components/ui';
	import ConfirmTextField from '$lib/components/ui/ConfirmTextField.svelte';
	import { t } from '$lib/i18n/ns/gpu-external';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';

	/** On unless the manager turns it off here and types the name of the server. */
	let { draft }: { draft: ResidentDraft } = $props();
	const id = $props.id();
	const server = $derived(draft.external);
</script>

<section class="min-w-0 space-y-3" aria-labelledby={`${id}-title`}>
	<h3 id={`${id}-title`} class="text-sm font-semibold text-ink-0">{t('reboot.title')}</h3>
	<div>
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-0">
			<input type="checkbox" role="switch" class="shrink-0 accent-accent" checked={server.noReboot} aria-describedby={`${id}-help`}
				onchange={(event) => { server.noReboot = event.currentTarget.checked; }} />
			{t('reboot.off')}
		</label>
		<p id={`${id}-help`} class="text-sm text-ink-2">{t('reboot.offHelp')}</p>
	</div>
	{#if !server.noReboot}
		<Alert tone="warning">{t('reboot.onHelp')}</Alert>
		{#if draft.name.trim()}
			<ConfirmTextField id={`${id}-name`} expected={draft.name.trim()} bind:value={server.rebootName} help={t('reboot.confirm')} />
		{/if}
	{/if}
</section>
