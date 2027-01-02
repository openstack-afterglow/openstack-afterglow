<script lang="ts">
	import { formatNumber } from '$lib/utils/format';
	import { t } from '$lib/i18n/ns/host-providers';
	import type { GpuSource, HypervisorRow } from './hostInventory';
	import { summarizeProviders } from './hostProviders';
	import type { HostProviders } from './hostProviders.svelte';

	let { providers, hypervisors, gpu, ready }: {
		providers: HostProviders;
		hypervisors: HypervisorRow[];
		gpu: GpuSource;
		/** The host list has been read at least once. */
		ready: boolean;
	} = $props();
	const groups = $derived(providers.data && ready ? summarizeProviders(providers.data, hypervisors, gpu) : null);
</script>

<!-- One line that scrolls sideways: organizations that arrive later must not push the table down. -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div class="provider-summary" role="group" aria-label={t('hostProviders.summary')} tabindex="0">
	<span>{t('hostProviders.summary')}</span>
	{#if groups}
		{#if providers.failed}<span class="text-state-warning-text">{t('hostProviders.lastKnown')}</span>{/if}
		{#each groups as group (group.domainId)}
			<span data-provider-summary={group.domainId ?? 'platform'}>
				<span class="text-ink-0">{group.name ?? t('hostProviders.platform')}</span>
				<span class="tabular-nums">{t('hostProviders.hosts', { count: formatNumber(group.hosts) })} · {group.gpuUnknown ? t('hostProviders.gpusUnknown') : t('hostProviders.gpus', { used: formatNumber(group.gpuUsed), total: formatNumber(group.gpuTotal) })}{#if group.externalServers} · {t('hostProviders.external', { servers: formatNumber(group.externalServers), gpus: formatNumber(group.externalGpus) })}{/if}</span>
			</span>
		{/each}
	{:else}<span>{t(providers.failed ? 'hostProviders.unknown' : 'hostProviders.loading')}</span>{/if}
</div>

<style>
	.provider-summary { display: flex; gap: 1.25rem; height: 2rem; align-items: center; overflow-x: auto; overflow-y: hidden; white-space: nowrap; font-size: 0.75rem; color: var(--color-ink-2); scrollbar-width: thin; }
	.provider-summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
</style>
