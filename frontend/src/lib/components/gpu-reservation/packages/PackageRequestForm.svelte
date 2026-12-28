<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Field, FormModal, TextareaInput, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { t as tp } from '$lib/i18n/ns/gpu-packages';
	import { REQUESTS_PATH, callErrorText, type KnownSource } from '$lib/utils/gpuPackageRequests';
	import { parsePackages } from '$lib/utils/gpuPackages';
	import ApprovedAptTemplatePicker from './ApprovedAptTemplatePicker.svelte';
	import type { AptTemplate } from '$lib/utils/gpuAptTemplates';

	/** For people with a booking: asks the managers, changes nothing on the instance. */
	let { residentId, names = '', token, projectId, onclose, onsent }: {
		residentId: string;
		known?: KnownSource[];
		names?: string;
		token: string;
		projectId: string;
		onclose: () => void;
		onsent: () => void;
	} = $props();
	const id = $props.id();
	const MAX = 32;
	// svelte-ignore state_referenced_locally (the form starts with it and owns it from then on)
	let text = $state(names);
	let template = $state.raw<AptTemplate | null>(null);
	let reason = $state('');
	let sending = $state(false);
	let touched = $state(false);
	let error = $state('');
	const parsed = $derived(parsePackages(text));
	const packagesError = $derived(parsed.invalid.length ? tp('packages.invalid', { names: parsed.invalid.join(', ') })
		: parsed.names.length > MAX ? tp('packages.tooMany', { max: MAX }) : undefined);
	const reasonError = $derived(touched && reason.trim().length < 5 ? t('request.reasonHelp') : undefined);

	async function send(): Promise<void> {
		touched = true;
		if (sending || (!template && (packagesError || !parsed.names.length)) || reason.trim().length < 5) return;
		sending = true;
		error = '';
		try {
			await api.post(REQUESTS_PATH, { resident_id: residentId, ...(template ? { template: { id: template.id, version: template.version } } : { packages: parsed.names }), reason: reason.trim() }, token, projectId);
			onsent();
		} catch (caught) {
			error = callErrorText(caught);
		} finally {
			sending = false;
		}
	}
</script>

<FormModal open title={t('request')} submitting={sending} submitLabel={t('request.send')} onClose={onclose} onSubmit={() => void send()}>
	<div class="space-y-4">
		<p class="text-sm text-ink-2">{t('request.intro')}</p>
		<ApprovedAptTemplatePicker {token} {projectId} bind:value={template} disabled={sending} />
		{#if !template}
		<Field label={tp('packages')} for={`${id}-packages`} required help={tp('packages.help', { max: MAX })}
			error={packagesError ?? (touched && !parsed.names.length ? tp('packages.help', { max: MAX }) : undefined)}>
			<TextInput id={`${id}-packages`} bind:value={text} maxlength={4000} autocomplete="off" spellcheck={false} disabled={sending} ariaInvalid={Boolean(packagesError)} />
		</Field>
		{/if}
		<Field label={t('request.reason')} for={`${id}-reason`} required help={t('request.reasonHelp')} error={reasonError}>
			<TextareaInput id={`${id}-reason`} bind:value={reason} rows={3} maxlength={1000} disabled={sending} ariaInvalid={Boolean(reasonError)} />
		</Field>
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
	</div>
</FormModal>
