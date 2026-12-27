<script lang="ts">
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/gpu-create';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { t as tn } from '$lib/i18n/ns/gpu-reservation';
	import { HOST_KEY_COMMAND, hostKeyName } from '$lib/stores/externalServer.svelte';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import GpuSpec from '../GpuSpec.svelte';
	import CommandBlock from '../CommandBlock.svelte';
	import ManagementKey from '../ManagementKey.svelte';
	import ServerSetup from '../ServerSetup.svelte';
	import ExternalRebootChoice from './ExternalRebootChoice.svelte';

	let { draft, managementAccount, managementPublicKey }: {
		draft: ResidentDraft;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
	} = $props();
	const SECTION = 'min-w-0 space-y-3 rounded-lg border border-line bg-surface-base p-4 md:p-5';
	const SUMMARY = "flex min-h-11 w-fit cursor-pointer items-center gap-2 text-sm font-medium text-accent before:content-['▸'] [[open]>&]:before:content-['▾']";
	const id = $props.id();
	const server = $derived(draft.external);
	const setup = $derived(draft.externalSetup);
	/** Without a command of its own the steps by hand are the way to go. */
	// svelte-ignore state_referenced_locally
	let manual = $state(!draft.setupAvailable);

	// Whatever changes what the command was made for ends it.
	$effect(() => draft.externalSetup.sync());

	function typed(event: Event, apply: (value: string) => void): void {
		if (event.currentTarget instanceof HTMLInputElement) apply(event.currentTarget.value);
	}
</script>

{#snippet heading(number: number, name: string, title: string)}
	<h3 id={`${id}-${name}`} class="flex items-center gap-3 text-base font-semibold text-ink-0">
		<span class="flex size-7 flex-none items-center justify-center rounded-full border border-line-2 text-sm tabular-nums">{number}</span>
		{title}
	</h3>
{/snippet}

<div class="space-y-4">
	<!-- What the server is being checked with stays as it is until that has ended. -->
	<fieldset class="min-w-0 space-y-4" disabled={setup.locked}>
	<section class={SECTION} aria-labelledby={`${id}-connect`}>
		{@render heading(1, 'connect', t('connect.title'))}
		<div class="grid gap-4 md:grid-cols-2">
			<Field label={tn('resident.name')} for={`${id}-name`} help={tc('disk.nameHelp') + ' ' + tn('resident.nameHint', { count: draft.name.length, max: 63 })} required>
				<TextInput id={`${id}-name`} name="name" value={draft.name} maxlength={63} autocomplete="off" required oninput={(event) => typed(event, (value) => { draft.name = value; })} />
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
	</section>

	<section class={SECTION} aria-labelledby={`${id}-consent`}>
		{@render heading(2, 'consent', t('consent.title'))}
		<Alert tone="warning" title={t('root.title')}>
			<p>{t('root.body')}</p>
			<label class="mt-2 flex min-h-11 items-center gap-2 text-ink-0">
				<input type="checkbox" class="shrink-0 accent-accent" checked={server.accepted} onchange={(event) => { server.accepted = event.currentTarget.checked; }} />
				{t('root.accept')}
			</label>
		</Alert>
		<ExternalRebootChoice {draft} />
	</section>
	</fieldset>

	<section class={SECTION} aria-labelledby={`${id}-setup`}>
		{@render heading(3, 'setup', t('setup.title'))}
		<ServerSetup {setup} available={draft.setupAvailable} help={t('setup.help')} first={t('setup.first')} fullCommand={server.setupCommand} />
	</section>

	{#if !setup.locked}
		<section class={SECTION} aria-labelledby={`${id}-manual`}>
			{@render heading(4, 'manual', t('manual.title'))}
			<p class="text-sm text-ink-2">{t('manual.help')}</p>
			<details bind:open={manual}>
				<summary class={SUMMARY}>{t('manual.show')}</summary>
				<div class="space-y-3">
					<h4 class="text-sm font-semibold text-ink-0">{t('key.title')}</h4>
					<Button type="button" variant="secondary" disabled={!server.canReadKey} ariaBusy={server.working === 'key'} onclick={() => void server.readKey()}>{t('key.read')}</Button>
					{#if server.key}
						{@const type = hostKeyName(server.key.key_type)}
						<dl class="min-w-0 rounded-lg border border-line-2 p-3">
							<dt class="text-sm text-ink-2">{t('key.found', { type })}</dt>
							<dd class="mt-1 font-mono text-base font-semibold text-ink-0 [overflow-wrap:anywhere]">{server.key.fingerprint}</dd>
						</dl>
						<p class="text-sm text-ink-2">{t('key.help')}</p>
						<CommandBlock command={HOST_KEY_COMMAND} label={t('key.title')} />
						<p class="text-sm text-ink-1">{t('key.types', { type })}</p>
						<label class="flex min-h-11 items-center gap-2 text-sm font-medium text-ink-0">
							<input type="checkbox" class="shrink-0 accent-accent" checked={server.confirmed} onchange={(event) => { server.confirmed = event.currentTarget.checked; }} />
							{t('key.confirm')}
						</label>
					{/if}
					<h4 class="text-sm font-semibold text-ink-0">{t('check.title')}</h4>
					<Button type="button" variant="secondary" disabled={!server.canCheck} ariaBusy={server.working === 'check'} onclick={() => void server.check()}>{t('check.run')}</Button>
					<div role="status" class="space-y-3">
						{#if server.error}<Alert tone="danger">{server.error}</Alert>{/if}
						{#if server.problem}<Alert tone="danger">{server.problem}</Alert>{/if}
						{#if server.facts && server.usable}
							<Alert tone="success">
								<p>{t('check.ok')}</p>
								<dl class="mt-2 grid gap-x-4 gap-y-1 text-ink-1 sm:grid-cols-[auto_minmax(0,1fr)]">
									<dt class="text-ink-2">{t('os')}</dt>
									<dd class="break-words">{server.facts.os || '—'}</dd>
									<dt class="text-ink-2">GPU</dt>
									<dd class="min-w-0"><GpuSpec row={{ gpu_profile: '', ...server.facts }} /></dd>
								</dl>
							</Alert>
							{#if server.facts.architecture === 'arm64'}<Alert tone="warning">{t('hardware.armWarning')}</Alert>{/if}
							{#if server.facts.warnings.length}
								<Alert tone="warning">
									<ul class="list-disc space-y-1 ps-5">{#each server.facts.warnings as warning (warning)}<li>{t(`warning.${warning}`)}</li>{/each}</ul>
								</Alert>
							{/if}
						{/if}
					</div>
					{#if managementAccount && managementPublicKey}
						<details>
							<summary class={SUMMARY}>{t('setup.account')}</summary>
							<ManagementKey management="external" account={server.userReady ? server.user : managementAccount} publicKey={managementPublicKey} />
						</details>
					{/if}
				</div>
			</details>
		</section>
	{/if}
</div>
