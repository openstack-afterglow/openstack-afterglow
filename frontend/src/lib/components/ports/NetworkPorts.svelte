<script lang="ts">
	import PortGrid from './PortGrid.svelte';
	import PortSection from './PortSection.svelte';
	import { portKind, portState, type PanelPort } from './ports';
	import { useProjectPorts } from './projectPorts.svelte';
	import { t } from '$lib/i18n/ns/port-panel';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { NetworkDetail } from '$lib/types/networks';

	let { network }: { network: Pick<NetworkDetail, 'id' | 'name' | 'routers'> } = $props();
	const source = useProjectPorts(() => ({ key: 'network_id', id: network.id }), () => network);

	const ports = $derived(source.rows.filter(port => port.network_id === network.id).map((port, index): PanelPort => {
		const kind = portKind(port.device_owner);
		const id = port.device_id;
		let href: string | undefined;
		if (id && kind === 'instance') href = `/dashboard/compute/instances/${encodeURIComponent(id)}`;
		else if (id && (kind === 'router' || kind === 'external')) href = `/dashboard/network/routers/${encodeURIComponent(id)}`;
		return {
			id: port.id, label: port.name || String(index + 1), kind, state: portState(port.status), status: port.status,
			detail: [port.mac_address, ...(port.fixed_ips ?? []).map(ip => ip.ip_address)].filter(Boolean).join(' · '),
			peer: network.routers.find(router => router.id === id)?.name || port.fixed_ips?.[0]?.ip_address || id?.slice(0, 8), href,
		};
	}));
</script>

<PortSection title={`${t('ports')} · ${network.name || network.id}`}>
	{#if source.failed}<p class="text-sm text-state-danger-text" role="alert">{t('unavailable')}</p>{/if}
	{#if ports.length || source.loaded}<PortGrid {ports} />
	{:else if !source.failed}<LoadingState variant="section" />{/if}
</PortSection>
