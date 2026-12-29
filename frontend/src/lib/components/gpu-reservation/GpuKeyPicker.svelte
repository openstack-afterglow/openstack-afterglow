<script lang="ts">
	import { Field, SelectInput, TextareaInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import type { GpuSshKey } from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import GpuGithubKeys from './GpuGithubKeys.svelte';
	import { keyOptions, type GpuKeySource } from './gpuSshKeys';

	/** One public key for a booking: a saved one, a pasted one or those of a GitHub account. */
	let {
		id, keypairs, registeredKeys, source = $bindable(), option = $bindable(), githubUsername = $bindable(''), publicKey = $bindable(''),
		savePasted = $bindable(true), publicKeyError = '', disabled = false, required = true,
	}: {
		id: string;
		keypairs: Keypair[];
		registeredKeys: GpuSshKey[];
		source: GpuKeySource;
		/** One of `keyOptions`. */
		option: string;
		githubUsername?: string;
		publicKey?: string;
		savePasted?: boolean;
		publicKeyError?: string;
		disabled?: boolean;
		/** False inside of another form, which must not wait for this field. */
		required?: boolean;
	} = $props();

	const options = $derived(keyOptions(keypairs, registeredKeys));
</script>

<fieldset class="space-y-2" {disabled}>
	<legend class="text-sm font-medium text-ink-1">{t('reserve.keySource')}</legend>
	<div class="flex flex-wrap gap-x-4">
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-key-source`} checked={source === 'mine'} onchange={() => (source = 'mine')} />{t('keys.title')}</label>
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-key-source`} checked={source === 'paste'} onchange={() => (source = 'paste')} />{t('reserve.pastedKey')}</label>
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-key-source`} checked={source === 'github'} onchange={() => (source = 'github')} />{ti('gpuReservation.github')}</label>
	</div>
	{#if source === 'mine'}
		<Field label={t('reserve.sshKeyField')} for={`${id}-key-id`} {required} help={keypairs.length ? t('reserve.keypairLinked') : undefined}>
			<SelectInput id={`${id}-key-id`} name="ssh_key" value={option}
				onchange={(event) => (option = (event.currentTarget as HTMLSelectElement).value)} {required} disabled={!options.length}>
				{#if !options.length}<option value="">{t('keys.empty')}</option>{/if}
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
	{:else if source === 'github'}
		<GpuGithubKeys id={`${id}-github`} bind:username={githubUsername} {required} {disabled} />
	{:else}
		<Field label={t('reserve.publicKey')} for={`${id}-public-key`} {required} help={t('reserve.publicKeyHint')} error={publicKeyError}>
			<TextareaInput id={`${id}-public-key`} bind:value={publicKey} rows={3} maxlength={1400} {required} ariaInvalid={Boolean(publicKeyError)} />
		</Field>
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={savePasted} />{t('keys.savePasted')}</label>
	{/if}
</fieldset>
