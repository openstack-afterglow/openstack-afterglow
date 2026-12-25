<script lang="ts">
	import { Field, Pill, SelectInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-create';
	import { t as tv } from '$lib/i18n/ns/gpu-vpn';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';
	import type { SshReach } from '$lib/types/gpuReservation';
	import ManagementKey from '../ManagementKey.svelte';
	import ResidentChecks from './ResidentChecks.svelte';

	let { draft, vpnAvailable, vpnOnlyAvailable, managementAccount, managementPublicKey }: {
		draft: ResidentDraft;
		vpnAvailable: boolean;
		vpnOnlyAvailable: boolean;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
	} = $props();
	const id = $props.id();
	const TONES: Record<SshReach, 'success' | 'warning' | 'danger' | 'neutral'> = { open: 'success', limited: 'warning', closed: 'danger', unknown: 'neutral' };
</script>

<div class="space-y-5">
	<Field label={tw('config.network.label')} for={`${id}-network`}>
		<SelectInput id={`${id}-network`} name="network_id" bind:value={draft.networkId}>
			<option value="">{tw('config.network.default')}</option>
			{#each draft.networks as network (network.id)}
				<option value={network.id}>{tw('config.network.option', { name: network.name || network.id, isDefault: false, isExternal: Boolean(network.is_external), isShared: Boolean(network.is_shared) })}</option>
			{/each}
		</SelectInput>
	</Field>
	{#if vpnAvailable}
		<div>
			<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-0">
				<input type="checkbox" name="vpn_only" class="accent-accent" bind:checked={draft.vpnOnly} disabled={!vpnOnlyAvailable} aria-describedby={`${id}-vpn-help`} />{tv('create.vpnOnly')}
			</label>
			<p id={`${id}-vpn-help`} class="max-w-3xl text-sm text-ink-2">{vpnOnlyAvailable ? tv('create.vpnOnlyHelp') : tv('create.vpnOnlyNeedsSetup')}</p>
		</div>
	{/if}
	<fieldset class="min-w-0" data-tour="gpu-create-groups" aria-describedby={`${id}-groups-help`}>
		<legend class="text-sm font-medium text-ink-0">{tw('config.securityGroup.label')}</legend>
		<p id={`${id}-groups-help`} class="mb-2 max-w-3xl text-sm text-ink-2">{draft.privateOnly ? t('groups.privateHelp') : t('groups.help')}</p>
		{#if draft.groups === null}
			<p class="text-sm text-ink-2">{t('groups.unread')}</p>
		{:else}
			<ul class="divide-y divide-line rounded-lg border border-line">
				{#each draft.groups as group (group.id)}
					{@const attached = group.name === 'default' && !draft.privateOnly && (draft.defaultAttached || draft.securityGroups.length === 0)}
					<li>
						<label class="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm text-ink-0">
							<input type="checkbox" name="security_groups" value={group.name} class="accent-accent" checked={attached || draft.securityGroups.includes(group.name)} disabled={attached && !draft.securityGroups.includes(group.name)} onchange={() => draft.toggleGroup(group.name)} />
							<span class="min-w-0 flex-1 break-all">{group.name}{#if attached}<span class="ml-2 text-xs text-ink-2">{t('groups.attached')}</span>{/if}</span>
							{#if !draft.privateOnly}<Pill tone={TONES[group.ssh]}>{t(`reach.${group.ssh}`)}</Pill>{/if}
						</label>
					</li>
				{/each}
			</ul>
		{/if}
	</fieldset>
	<ResidentChecks {draft} />
	{#if managementAccount && managementPublicKey}
		<ManagementKey management="managed" account={managementAccount} publicKey={managementPublicKey} />
	{/if}
</div>
