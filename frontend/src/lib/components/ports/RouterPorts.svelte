<script lang="ts">
	import PortCable from './PortCable.svelte';
	import PortSection from './PortSection.svelte';
	import { portState } from './ports';
	import { useProjectPorts } from './projectPorts.svelte';
	import { auth } from '$lib/stores/auth';
	import type { RouterDetail } from '$lib/types/router';
	import { t } from '$lib/i18n/ns/port-panel';

	let { router }: { router: RouterDetail } = $props();
	// 라우터 상세 응답에는 포트 상태가 없다. 프로젝트 포트 목록에 없는 포트(외부 게이트웨이 등)는 불명으로 둔다.
	const source = useProjectPorts(() => ({ key: 'device_id', id: router.id }), () => router);
	const portOf = (id: string, ip: string) => source.rows.find(port => port.id === id) ?? source.rows.find(port => port.fixed_ips?.some(fixed => fixed.ip_address === ip));
	const own = $derived(router.project_id === $auth.projectId);
	const networkHref = (id: string) => own ? `/dashboard/network/networks/${encodeURIComponent(id)}` : undefined;
</script>

<PortSection title={`${router.name || t('router')} · ${t('connections')}`}>
	{#if router.external_gateway_network_id}
		<PortCable logical port={{ id: router.external_gateway_network_id, label: t('external'), kind: 'external', state: 'unknown' }}
			peer={router.external_gateway_network_name || router.external_gateway_network_id} href={networkHref(router.external_gateway_network_id)} />
	{/if}
	{#each router.interfaces as iface, index (`${iface.id}:${iface.subnet_id}`)}
		{@const port = portOf(iface.id, iface.ip_address)}
		<PortCable port={{ id: iface.id, label: port?.name || `${t('router')} ${index + 1}`, detail: [iface.ip_address, port?.mac_address].filter(Boolean).join(' · '), kind: 'router', state: portState(port?.status), status: port?.status }}
			peer={iface.subnet_name || iface.subnet_id} href={networkHref(iface.network_id)} />
	{:else}
		{#if !router.external_gateway_network_id}<p class="text-sm text-ink-2">{t('empty')}</p>{/if}
	{/each}
</PortSection>
