<script lang="ts">
	import { Field, SelectInput, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tv } from '$lib/i18n/ns/gpu-vpn';
	import { SSH_USER_PATTERN, type LinkChoice, type ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import ManagementKey from '../ManagementKey.svelte';
	import ResidentChecks from './ResidentChecks.svelte';

	let { draft, managementAccount, managementPublicKey }: {
		draft: ResidentDraft;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
	} = $props();
	const id = $props.id();
	function choiceLabel({ instance, address, private: inside }: LinkChoice): string {
		return [instance.name, instance.flavor_display_name || instance.flavor_name || instance.flavor_id || '—',
			inside ? tv('create.privateAddress', { address }) : address].join(' · ');
	}
</script>

<div class="space-y-5">
	<Field label={t('management.instance')} for={`${id}-instance`} required>
		<SelectInput id={`${id}-instance`} name="instance_id" bind:value={draft.instanceId} required disabled={draft.linkChoices.length === 0}>
			<option value="" disabled>{draft.linkChoices.length ? t('management.selectInstance') : t('management.noInstances')}</option>
			{#each draft.linkChoices as choice (choice.instance.id)}<option value={choice.instance.id}>{choiceLabel(choice)}</option>{/each}
		</SelectInput>
	</Field>
	{#if managementAccount && managementPublicKey}
		<ManagementKey management="linked" account={managementAccount} publicKey={managementPublicKey} />
	{/if}
	<Field label={t('management.sshUser')} for={`${id}-ssh-user`} help={t('management.sshUserHelp')} required>
		<TextInput id={`${id}-ssh-user`} name="ssh_user" value={draft.sshUser} maxlength={32} pattern={SSH_USER_PATTERN.source} autocomplete="off" required oninput={(event) => {
			if (event.currentTarget instanceof HTMLInputElement) draft.sshUser = event.currentTarget.value;
		}} />
	</Field>
	<ResidentChecks {draft} />
</div>
