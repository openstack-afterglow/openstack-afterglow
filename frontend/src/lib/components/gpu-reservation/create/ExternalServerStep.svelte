<script lang="ts">
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/gpu-create';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { t as tn } from '$lib/i18n/ns/gpu-reservation';
	import { HOST_KEY_COMMAND } from '$lib/stores/externalServer.svelte';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import { gpuLabel } from '$lib/utils/residentGpu';
	import CommandBlock from '../CommandBlock.svelte';
	import ManagementKey from '../ManagementKey.svelte';
	import ExternalRebootChoice from './ExternalRebootChoice.svelte';

	let { draft, managementAccount, managementPublicKey }: {
		draft: ResidentDraft;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
	} = $props();
	const id = $props.id();
	const server = $derived(draft.external);

	function typed(event: Event, apply: (value: string) => void): void {
		if (event.currentTarget instanceof HTMLInputElement) apply(event.currentTarget.value);
	}
</script>

<div class="space-y-6">
	<div class="grid gap-4 md:grid-cols-2">
		<Field label={tn('resident.name')} for={`${id}-name`} help={tc('disk.nameHelp')} required>
			<TextInput id={`${id}-name`} name="name" value={draft.name} maxlength={64} autocomplete="off" required oninput={(event) => typed(event, (value) => { draft.name = value; })} />
		</Field>
		<Field label={tr('management.sshUser')} for={`${id}-user`} help={tr('management.sshUserHelp')} required>
			<TextInput id={`${id}-user`} name="ssh_user" value={server.user} maxlength={32} autocomplete="off" required oninput={(event) => typed(event, (value) => { server.user = value; })} />
		</Field>
		<Field label={t('address')} for={`${id}-address`} help={t('addressHelp')} required>
			<TextInput id={`${id}-address`} name="address" value={server.address} maxlength={64} autocomplete="off" required oninput={(event) => typed(event, (value) => { server.address = value; })} />
		</Field>
		<Field label={t('port')} for={`${id}-port`} required>
			<TextInput id={`${id}-port`} name="ssh_port" type="number" min={1} max={65535} value={String(server.port)} required oninput={(event) => typed(event, (value) => { server.port = Number(value); })} />
		</Field>
	</div>

	<section class="min-w-0 space-y-3" aria-labelledby={`${id}-setup`}>
		<h3 id={`${id}-setup`} class="text-sm font-semibold text-ink-0">{t('setup.title')}</h3>
		<p class="text-sm text-ink-2">{t('setup.help')}</p>
		{#if server.setupCommand}<CommandBlock command={server.setupCommand} label={t('setup.title')} />{/if}
		{#if managementAccount && managementPublicKey}
			<ManagementKey management="external" account={server.userReady ? server.user : managementAccount} publicKey={managementPublicKey} />
		{/if}
	</section>

	<section class="min-w-0 space-y-3" aria-labelledby={`${id}-key`}>
		<h3 id={`${id}-key`} class="text-sm font-semibold text-ink-0">{t('key.title')}</h3>
		<Button type="button" variant="secondary" disabled={!server.canReadKey} ariaBusy={server.working === 'key'} onclick={() => void server.readKey()}>{t('key.read')}</Button>
		{#if server.key}
			<dl class="min-w-0 text-sm">
				<dt class="text-ink-2">{t('key.found', { type: server.key.key_type })}</dt>
				<dd class="font-mono text-ink-0 [overflow-wrap:anywhere]">{server.key.fingerprint}</dd>
			</dl>
			<p class="text-sm text-ink-2">{t('key.help')}</p>
			<CommandBlock command={HOST_KEY_COMMAND} label={t('key.title')} />
			<label class="flex min-h-11 items-center gap-2 text-sm text-ink-0">
				<input type="checkbox" class="shrink-0 accent-accent" checked={server.confirmed} onchange={(event) => { server.confirmed = event.currentTarget.checked; }} />
				{t('key.confirm')}
			</label>
		{/if}
	</section>

	<section class="min-w-0 space-y-3" aria-labelledby={`${id}-check`}>
		<h3 id={`${id}-check`} class="text-sm font-semibold text-ink-0">{t('check.title')}</h3>
		<Button type="button" variant="secondary" disabled={!server.canCheck} ariaBusy={server.working === 'check'} onclick={() => void server.check()}>{t('check.run')}</Button>
		<div role="status" class="space-y-3">
			{#if server.error}<Alert tone="danger">{server.error}</Alert>{/if}
			{#if server.problem}<Alert tone="danger">{server.problem}</Alert>{/if}
			{#if server.facts && server.usable}
				<Alert tone="success">
					<p>{t('check.ok')}</p>
					<p class="mt-1 break-words">{t('os')}: {server.facts.os || '—'} · GPU: {gpuLabel({ gpu_profile: '', gpu_count: server.facts.gpu_count, gpus: server.facts.gpus })}</p>
				</Alert>
				{#if server.facts.warnings.length}
					<Alert tone="warning">
						<ul class="list-disc space-y-1 ps-5">{#each server.facts.warnings as warning (warning)}<li>{t(`warning.${warning}`)}</li>{/each}</ul>
					</Alert>
				{/if}
			{/if}
		</div>
	</section>

	<ExternalRebootChoice {draft} />

	<Alert tone="warning" title={t('root.title')}>
		<p>{t('root.body')}</p>
		<label class="mt-2 flex min-h-11 items-center gap-2 text-ink-0">
			<input type="checkbox" class="shrink-0 accent-accent" checked={server.accepted} onchange={(event) => { server.accepted = event.currentTarget.checked; }} />
			{t('root.accept')}
		</label>
	</Alert>
</div>
