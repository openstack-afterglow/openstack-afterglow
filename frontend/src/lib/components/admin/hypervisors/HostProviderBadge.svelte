<script lang="ts">
	import { t } from '$lib/i18n/ns/host-providers';
	import type { HostProviders } from './hostProviders.svelte';

	/** One line of text, so the fixed row height of the host table does not change. */
	let { providers, hostId }: { providers: HostProviders; hostId: string } = $props();
	const provider = $derived(providers.of(hostId));
	const text = $derived(provider ? provider.name ?? t('hostProviders.platform') : t(providers.failed ? 'hostProviders.unknown' : 'hostProviders.loading'));
</script>

<span class="host-provider" class:organization={Boolean(provider?.domainId)} data-provider={provider ? provider.domainId ?? 'platform' : 'unknown'} title={`${t('hostProviders.label')}: ${text}`}>{text}</span>

<style>
	.host-provider { color: var(--color-ink-2); }
	.organization { color: var(--color-accent); font-weight: 500; }
</style>
