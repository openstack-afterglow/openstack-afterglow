<script lang="ts">
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/host-providers';
	import HostProviderBadge from './HostProviderBadge.svelte';
	import type { HostProviders } from './hostProviders.svelte';

	let { providers, hostId }: { providers: HostProviders; hostId: string } = $props();
	const uid = $props.id();
	const record = $derived(providers.data?.hosts.find((row) => row.host_id === hostId) ?? null);
	/** The empty value of the select is the platform. */
	const current = $derived(record?.provider_domain_id ?? '');
	// A background refresh must not replace what the administrator is choosing.
	let draft = $state<string | null>(null);
	let reason = $state('');
	let saving = $state(false);
	let error = $state('');
	let done = $state(false);
	const options = $derived((providers.data?.domains ?? []).filter((domain) => domain.selectable || domain.id === current));
	const choice = $derived(draft ?? current);

	async function save() {
		if (saving || choice === current) return;
		saving = true;
		done = false;
		error = '';
		try {
			await providers.save(hostId, choice || null, reason);
			draft = null;
			reason = '';
			done = true;
		} catch (cause) {
			error = cause instanceof Error ? cause.message : t('hostProviders.failed');
		} finally {
			saving = false;
		}
	}
</script>

<section class="space-y-3 border-b border-line p-4" aria-labelledby={`${uid}-title`}>
	<div class="flex flex-wrap items-baseline justify-between gap-2 text-sm">
		<h2 id={`${uid}-title`} class="font-medium text-ink-0">{t('hostProviders.title')}</h2>
		<HostProviderBadge {providers} {hostId} />
	</div>
	<p class="text-xs text-ink-2">{t('hostProviders.help')}{#if record?.updated_at}{' '}{t('hostProviders.changedAt', { time: new Date(record.updated_at).toLocaleString(intlLocale()) })}{/if}</p>
	{#if providers.data}
		<form class="space-y-3" onsubmit={(event) => { event.preventDefault(); void save(); }}>
			<Field label={t('hostProviders.select')} for={`${uid}-domain`} help={providers.data.domains_complete ? undefined : t('hostProviders.domainsIncomplete')}>
				<SelectInput id={`${uid}-domain`} disabled={saving} bind:value={() => choice, (value) => { draft = value; done = false; }}>
					<option value="">{t('hostProviders.platform')}</option>
					{#if current && !options.some((domain) => domain.id === current)}<option value={current}>{current}</option>{/if}
					{#each options as domain (domain.id)}<option value={domain.id}>{domain.name}</option>{/each}
				</SelectInput>
			</Field>
			{#if choice !== current}
				<Field label={t('hostProviders.reason')} for={`${uid}-reason`} help={t('hostProviders.reasonHelp')}>
					<TextInput id={`${uid}-reason`} bind:value={reason} maxlength={255} disabled={saving} />
				</Field>
				<Button type="submit" variant="secondary" size="sm" disabled={saving} ariaBusy={saving}>{t(saving ? 'hostProviders.saving' : 'hostProviders.save')}</Button>
			{/if}
		</form>
	{/if}
	{#if error}<Alert tone="danger" title={t('hostProviders.failed')}>{error}</Alert>{/if}
	{#if done}<p class="text-xs text-ink-1" role="status">{t('hostProviders.saved')}</p>{/if}
</section>
