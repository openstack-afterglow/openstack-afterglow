<script lang="ts">
	import PortCable from './PortCable.svelte';
	import type { RouterDetail } from '$lib/types/router';
	import { t } from '$lib/i18n/ns/port-panel';
	let { router }: { router: RouterDetail } = $props();
</script>

<section class="my-3 grid min-w-0 gap-2" aria-label={t('connections')}>
	<header class="rounded-lg border border-line bg-surface-base p-3">
		<h3 class="font-semibold text-ink-0">{router.name || t('router')} · {t('connections')}</h3>
		<p class="text-sm text-ink-2">{router.status} · {t('logical')}</p>
	</header>
	{#if router.external_gateway_network_id}
		<PortCable port={{ id: router.external_gateway_network_id, label: t('external'), kind: 'external', state: 'unknown' }}
			peer={router.external_gateway_network_name || router.external_gateway_network_id}
			href={`/dashboard/network/networks/${encodeURIComponent(router.external_gateway_network_id)}`} />
	{/if}
	{#each router.interfaces as iface, index (`${iface.id}:${iface.subnet_id}`)}
		<PortCable port={{ id: iface.id, label: `${t('router')} ${index + 1}`, detail: iface.ip_address, kind: 'router', state: 'unknown' }}
			peer={iface.subnet_name || iface.subnet_id} href={`/dashboard/network/networks/${encodeURIComponent(iface.network_id)}`} />
	{/each}
</section>
