<script lang="ts">
	import PortGrid from './PortGrid.svelte';
	import { portKind, portState, type PanelPort } from './ports';
	import { t } from '$lib/i18n/ns/port-panel';
	import { auth } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { AdminNetworkDetail, NetworkDetail, PortInfo } from '$lib/types/networks';
	import type { PagedResponse } from '$lib/types/adminPort';

	let { network, admin = false }: { network: NetworkDetail | AdminNetworkDetail; admin?: boolean } = $props();
	type ScopedPort = PortInfo & { device_id?: string };
	let rows = $state<ScopedPort[]>([]);
	let pending = $state(true);
	let failure = $state(false);
	let marker = $state<string>();
	const segment = $derived(network as Partial<AdminNetworkDetail>);

	async function adminPage(networkId: string, token: string, project: string, after: string | undefined, signal?: AbortSignal) {
		const params = new URLSearchParams({ network_id: networkId, limit: '100' });
		if (after) params.set('marker', after);
		return api.get<PagedResponse<ScopedPort>>(`/api/v1/admin/all-ports?${params}`, token, project, { signal });
	}
	$effect(() => {
		const token = $auth.token, project = $auth.projectId, networkId = network.id, isAdmin = admin;
		const request = new AbortController();
		rows = []; marker = undefined; failure = false; pending = Boolean(token && project);
		if (token && project) {
			const promise = isAdmin
				? adminPage(networkId, token, project, undefined, request.signal)
				: api.get<ScopedPort[]>(`/api/v1/networks/ports?network_id=${encodeURIComponent(networkId)}`, token, project, { signal: request.signal });
			void promise.then(result => {
				if (request.signal.aborted) return;
				rows = (Array.isArray(result) ? result : result.items).filter(port => port.network_id === networkId);
				marker = Array.isArray(result) ? undefined : result.next_marker ?? undefined;
			}).catch(() => { if (!request.signal.aborted) failure = true; })
				.finally(() => { if (!request.signal.aborted) pending = false; });
		}
		return () => request.abort();
	});

	async function nextPage() {
		const token = $auth.token, project = $auth.projectId, id = network.id, after = marker;
		if (!token || !project || !after || pending) return;
		const owns = () => token === $auth.token && project === $auth.projectId && id === network.id && after === marker;
		pending = true; failure = false;
		try {
			const result = await adminPage(id, token, project, after);
			if (!owns()) return;
			const seen = new Set(rows.map(port => port.id));
			rows = [...rows, ...result.items.filter(port => port.network_id === id && !seen.has(port.id))];
			pending = false;
			marker = result.next_marker === after ? undefined : result.next_marker ?? undefined;
		} catch {
			if (owns()) { failure = true; pending = false; }
		}
	}

	const ports = $derived(rows.map((port, index): PanelPort => {
		const kind = portKind(port.device_owner);
		const id = port.device_id;
		const router = network.routers.find(router => router.id === id);
		const visibleInProject = !admin || port.project_id === $auth.projectId;
		let href: string | undefined;
		if (id && visibleInProject) {
			if (kind === 'instance') href = `/dashboard/compute/instances/${encodeURIComponent(id)}`;
			else if (kind === 'router' || kind === 'external') href = `/dashboard/network/routers/${encodeURIComponent(id)}`;
		}
		return { id: port.id, label: port.name || String(index + 1), kind, state: portState(port.status), status: port.status,
			detail: [port.mac_address, ...(port.fixed_ips ?? []).map(ip => ip.ip_address)].filter(Boolean).join(' · '), peer: router?.name || id, href };
	}));
</script>

<section class="my-4 min-w-0 space-y-2" aria-label={t('ports')}>
	<h3 class="font-semibold text-ink-0">{t('ports')} · {network.name || network.id}</h3>
	<p class="text-sm text-ink-2">{t('logical')}</p>
	{#if pending}<LoadingState variant="section" />{/if}
	{#if failure}<p class="text-state-danger-text" role="alert">{t('unavailable')}</p>{/if}
	{#if ports.length || (!failure && !pending)}<PortGrid {ports} />{/if}
	{#if marker}<button class="rounded-md border border-line px-3 py-2" onclick={nextPage} disabled={pending}>↓ {t('ports')}</button>{/if}
	{#if network.subnet_details.length || segment?.provider_network_type}
		<h4 class="text-sm font-semibold">{t('segments')}</h4>
		<ul class="grid gap-1 text-sm">
			{#if segment?.provider_network_type}
				<li class="flex flex-wrap items-center gap-2"><span class="rounded-md border border-accent px-2 font-mono">{segment.provider_network_type}{segment.provider_segmentation_id == null ? '' : ` ${segment.provider_segmentation_id}`}</span>{segment.provider_physical_network ?? ''}</li>
			{/if}
			{#each network.subnet_details as subnet (subnet.id)}
				<li class="flex flex-wrap items-center gap-2"><span class="rounded-md border border-accent px-2 font-mono">{subnet.cidr}</span>{subnet.name}</li>
			{/each}
		</ul>
	{/if}
</section>
