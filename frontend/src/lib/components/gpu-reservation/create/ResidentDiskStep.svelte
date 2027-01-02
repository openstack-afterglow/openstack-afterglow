<script lang="ts">
	import { Alert, Field, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-create';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { t as tn } from '$lib/i18n/ns/gpu-reservation';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import { auth } from '$lib/stores/auth';
	import { MAX_DISK_GB, type ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import ResidentProtectionCreate from '../ResidentProtectionCreate.svelte';

	let { draft }: { draft: ResidentDraft } = $props();
	const id = $props.id();
</script>

<div class="space-y-5">
	<Field label={tn('resident.name')} for={`${id}-name`} required help={t('disk.nameHelp') + ' ' + tn('resident.nameHint', { count: draft.name.length, max: 63 })} error={draft.missing === 'nameTaken' ? t('missing.nameTaken') : undefined}>
		<TextInput id={`${id}-name`} name="name" dataTourName="" bind:value={draft.name} maxlength={63} autocomplete="off" required />
	</Field>
	<Field label={tr('create.disk')} for={`${id}-disk`} required
		help={draft.minDisk > 1 ? tw('config.rootDisk.minimumHelp', { min: draft.minDisk }) : undefined}
		error={draft.missing === 'disk' ? tw('config.rootDisk.sizeInvalid', { min: draft.minDisk }) : undefined}>
		<TextInput id={`${id}-disk`} name="boot_volume_size_gb" type="number" inputmode="numeric" value={Number.isNaN(draft.disk) ? '' : String(draft.disk)} min={draft.minDisk} max={MAX_DISK_GB} step={1} required oninput={(event) => {
			if (event.currentTarget instanceof HTMLInputElement) draft.disk = event.currentTarget.valueAsNumber;
		}} />
	</Field>
	{#if draft.missing === 'diskQuota'}<Alert flat tone="warning">{t('missing.diskQuota')}</Alert>{/if}
	{#if $auth.token}
		<div class="border-t border-line pt-5" data-tour="gpu-create-protection">
			<ResidentProtectionCreate bind:value={draft.protection} bind:enabled={draft.protectionOn} bind:choice={draft.protectionChoice} diskGb={draft.diskValid ? draft.disk : undefined} token={$auth.token} projectId={draft.projectId} />
		</div>
	{/if}
</div>
