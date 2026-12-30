<script lang="ts">
	import { tick } from 'svelte';
	import { t } from '$lib/i18n/ns/topology';
	import { t as common } from '$lib/i18n/ns/common';
	import { api } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	import { auth, canWrite } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { TopologyData, TopologyTraffic } from '$lib/types/topology';
	import { buildWorkbench, cardKey, linkKey, search, type Kind, type Node } from './model';
	import type { Frame } from './layout';
	import { checkConnectivity, type Endpoint, type Policy, type Port } from './connectivity';
	import Palette from './Palette.svelte';
	import PortList from './PortList.svelte';
	import WorkbenchCanvas from './WorkbenchCanvas.svelte';

	let { data, traffic = null, admin = false, ondetail, onrefresh }: {
		data: TopologyData; traffic?: TopologyTraffic | null; admin?: boolean;
		ondetail?: (node: Node) => void; onrefresh?: () => void | Promise<void>;
	} = $props();
	const actions = ['start', 'stop', 'console'] as const;
	const inventory = createAdminInventoryApi();
	const model = $derived(buildWorkbench(data, admin
		? { project: inventory.scoped ? inventory.filter.projectId : null }
		: { project: $auth.projectId, projectName: $auth.projectName, domain: $auth.domainId, domainName: $auth.domainName }));
	const scope = $derived(JSON.stringify([$auth.userId, $auth.domainId, $auth.projectId, admin, admin ? inventory.filter.revision : null]));
	const storageKey = $derived(`topology.workbench.v2:${JSON.stringify([$auth.userId, $auth.domainId, $auth.projectId, admin, admin ? inventory.filter.domainId : null, admin ? inventory.filter.projectId : null])}`);
	let active = $state('');
	let activeNode = $derived(model.nodes.get(active));
	let canvas = $state<ReturnType<typeof WorkbenchCanvas>>();
	let query = $state(''), hitIndex = -1;
	let devices = $state(false), grouped = $state(true), benchWidth = $state(0);
	let menu = $state(false), menuButton = $state<HTMLButtonElement>();
	let report = $state(''), busy = $state(false);
	const kindKeys = { network: 'resource.networkSwitch', subnet: 'resource.subnet', instance: 'resource.instance', router: 'resource.router', lb: 'resource.loadBalancer' } as const satisfies Record<Kind, Parameters<typeof t>[0]>;
	const kind = (n: Node) => t(n.shape === 'external' ? 'network.external' : n.shape === 'shared' ? 'network.shared' : n.shape === 'database' ? 'card.database' : kindKeys[n.kind]);
	const label = (n: Node) => n.name || short(n.id);
	const hits = $derived(query.trim() ? search(model, query, label) : null);
	const hitCards = $derived(hits && new Set(hits.map(n => cardKey(model, n.key))));

	// 이름을 모르면 UUID 전체 대신 앞 8자리만 적는다. 같은 이름의 도메인도 앞 8자리로 구분한다.
	const short = (id: string) => id.slice(0, 8);
	function projectLabel(id: string) {
		return id ? model.owners.get(id)?.name ?? short(id) : t('domain.unknown');
	}
	const domainNames = $derived(new Map([...model.owners.values()].flatMap(o => o.domainId ? [[o.domainId, o.domainName] as const] : [])));
	function domainLabel(id: string) {
		const name = domainNames.get(id);
		if (!name) return t('domain.deleted', { id: short(id) });
		return [...domainNames.values()].filter(n => n === name).length > 1 ? `${name} (${short(id)})` : name;
	}
	const frameTitle = (frame: Frame) => frame.kind === 'domain' ? `${t('bench.domain')} · ${domainLabel(frame.id)}` : `${t('panel.project')} · ${projectLabel(frame.id)}`;
	function ownerLabel(node: Node) {
		const owner = model.owners.get(node.project);
		return owner ? `${owner.domainName ? `${domainLabel(owner.domainId!)} / ` : ''}${projectLabel(node.project)}` : '';
	}

	const narrow = $derived(benchWidth > 0 && benchWidth < 896);
	function clear() { active = ''; menu = false; report = ''; }
	function select(node: Node) {
		active = node.key; report = ''; menu = false;
		if (narrow) devices = false;
	}
	/** From the list: also bring the device into view once the panels have settled. */
	async function choose(node: Node) {
		select(node);
		await tick();
		requestAnimationFrame(() => canvas?.center(node.key));
	}
	function nextHit(e: KeyboardEvent) {
		if (e.key !== 'Enter' || e.isComposing || !hits?.length) return;
		e.preventDefault();
		hitIndex = (hitIndex + 1) % hits.length;
		canvas?.center(hits[hitIndex].key);
	}
	let menuOrigin: HTMLElement | null = null;
	async function openMenu(node: Node) {
		menuOrigin = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		active = node.key; menu = true; report = '';
		if (narrow) devices = false;
		await tick(); menuButton?.focus();
	}
	function closeMenu() { menu = false; menuOrigin?.focus(); }
	const base = (id: string) => `/api/v1/${admin ? 'admin/' : ''}instances/${encodeURIComponent(id)}`;
	async function fetchPolicy(node: Node, signal: AbortSignal): Promise<Policy> {
		const token = $auth.token ?? undefined, pid = $auth.projectId ?? undefined;
		if (node.kind === 'instance') {
			return api.get<Policy>(`${base(node.id)}/security-groups`, token, pid, { signal });
		}
		const network = node.kind === 'network' ? node.id : model.subnetNet.get(node.id);
		const device = node.kind === 'router' || node.kind === 'lb' ? node.id : null;
		if (!network && !device) return { ports: [], security_groups: [] };
		const query = new URLSearchParams(network ? { network_id: network } : { device_id: device! });
		let ports: Port[];
		let groups: Policy['security_groups'] = [];
		if (!admin) {
			[ports, groups] = await Promise.all([
				api.get<Port[]>(`/api/v1/networks/ports?${query}`, token, pid, { signal }),
				api.get<Policy['security_groups']>('/api/v1/security-groups', token, pid, { signal }).catch(() => []),
			]);
		} else {
			ports = [];
			query.set('limit', '100');
			const markers = new Set<string>();
			while (!signal.aborted) {
				const batch: { items: Port[]; next_marker: string | null } = await inventory.get(`/api/v1/admin/all-ports?${query}`, token, pid, { signal });
				ports.push(...batch.items);
				if (!batch.next_marker || markers.has(batch.next_marker)) break;
				markers.add(batch.next_marker); query.set('marker', batch.next_marker);
			}
		}
		const visible = ports.filter(port => (network ? port.network_id === network : port.device_id === device) && (node.kind !== 'subnet' || port.fixed_ips.some(ip => ip.subnet_id === node.id)));
		if (admin && node.kind === 'network') {
			// Read only projects actually represented by ports in the scoped result. Bound fan-out.
			const projects = [...new Set(visible.flatMap(p => p.project_id && p.security_group_ids?.length ? [p.project_id] : []))];
			for (let i = 0; i < projects.length && !signal.aborted; i += 4) {
				const results = await Promise.all(projects.slice(i, i + 4).map(project =>
					api.get<Policy['security_groups']>(`/api/v1/admin/instances/security-groups-for-project?project_id=${encodeURIComponent(project)}`, token, pid, { signal }).catch(() => [])));
				groups.push(...results.flat());
			}
		}
		return { ports: visible, security_groups: groups };
	}
	let info = $state<Policy | null>(null), infoError = $state(false), infoLoading = $state(false);
	$effect(() => {
		const node = activeNode;
		void scope; void $auth.token;
		info = null; infoError = false; infoLoading = false;
		if (!node || !['instance', 'network', 'subnet', 'router', 'lb'].includes(node.kind) || !$auth.token) return;
		const abort = new AbortController();
		infoLoading = true;
		void fetchPolicy(node, abort.signal).then(value => { if (!abort.signal.aborted) info = value; })
			.catch(() => { if (!abort.signal.aborted) infoError = true; })
			.finally(() => { if (!abort.signal.aborted) infoLoading = false; });
		return () => abort.abort();
	});
	let target = $state(''), aKey = $state(''), bKey = $state(''), protocol = $state<'tcp' | 'udp'>('tcp'), service = $state<number | undefined>(443);
	let peer = $state<Policy | null>(null), peerError = $state(false), peerLoading = $state(false);
	$effect(() => { void active; void scope; target = ''; aKey = ''; bKey = ''; });
	$effect(() => {
		const node = model.nodes.get(target);
		void scope; void $auth.token;
		peer = null; peerError = false; peerLoading = false; bKey = '';
		if (node?.kind !== 'instance' || !$auth.token) return;
		const abort = new AbortController();
		peerLoading = true;
		void fetchPolicy(node, abort.signal).then(value => { if (!abort.signal.aborted) peer = value; })
			.catch(() => { if (!abort.signal.aborted) peerError = true; })
			.finally(() => { if (!abort.signal.aborted) peerLoading = false; });
		return () => abort.abort();
	});
	function endpoints(value: Policy | null) {
		const rows = new Map<string, Endpoint>();
		if (value) for (const port of value.ports) for (const fixed of port.fixed_ips) {
			rows.set(`${port.id}/${fixed.ip_address}`, { port, ip: fixed.ip_address, groups: value.security_groups });
		}
		return rows;
	}
	const sources = $derived(endpoints(info)), peers = $derived(endpoints(peer));
	const targets = $derived([...model.nodes.values()].filter(n => n.kind === 'instance' && n.key !== active));
	const result = $derived.by(() => {
		const a = sources.get(aKey), b = peers.get(bKey);
		return a && b ? checkConnectivity(data, a, b, protocol, service ?? 0) : null;
	});
	const rates = $derived(activeNode?.kind === 'network' ? traffic?.networks[activeNode.id] : undefined);
	const statuses = $derived.by(() => {
		const statuses = new Map<string, string>();
		if (!info) return statuses;
		const byId = new Map(info.ports.map(p => [p.id, p]));
		const byAddress = new Map(info.ports.flatMap(p => p.fixed_ips.map(ip => [`${p.network_id}/${ip.ip_address}`, p] as const)));
		for (const c of [...model.byDevice.get(active) ?? [], ...model.links.get(activeNode?.kind === 'network' ? activeNode.id : '') ?? []]) {
			const port = (c.port && byId.get(c.port)) || byAddress.get(`${c.network}/${c.label}`);
			if (port) statuses.set(linkKey(c), port.admin_state_up === false ? 'DOWN' : port.status);
		}
		return statuses;
	});
	const mayAct = $derived(!!$auth.token && $canWrite && (!admin || $auth.isSystemAdmin) && activeNode?.kind === 'instance');
	function allowed(action: string, status?: string) { return action === 'start' ? status === 'SHUTOFF' : status === 'ACTIVE'; }
	async function action(act: 'start' | 'stop' | 'console') {
		const node = activeNode, owner = scope, token = $auth.token ?? undefined, projectId = $auth.projectId ?? undefined;
		if (!node || !mayAct || busy || !allowed(act, node.status)) return;
		const stillCurrent = () => owner === scope && token === $auth.token && node.key === active && mayAct;
		busy = true; report = '';
		try {
			if (!(await confirmDialog(t('bench.confirm', { name: node.name, action: t(`bench.${act}`) }) + (act === 'stop' ? `\n${t('bench.stopNote')}` : '')))) return;
			if (!stillCurrent() || !allowed(act, activeNode?.status)) return;
			if (act === 'console') {
				const response = await api.get<{ url: string }>(`${base(node.id)}/console`, token, projectId, { refresh: true });
				if (!stillCurrent()) return;
				const url = new URL(response.url, window.location.origin);
				if (!['https:', 'http:'].includes(url.protocol)) throw new Error('Unsupported console URL');
				window.open(url.href, '_blank', 'noopener,noreferrer');
			} else {
				await api.post(`${base(node.id)}/${act}`, {}, token, projectId);
				if (stillCurrent()) { report = t('bench.requested'); await onrefresh?.(); }
			}
		} catch { if (stillCurrent()) report = t('bench.failed'); }
		finally { busy = false; }
	}
</script>

<svelte:window onkeydown={(e) => { if (menu && e.key === 'Escape') closeMenu(); }} />
<div class="bench" bind:clientWidth={benchWidth}>
	<div class="panels" class:inspected={devices || !!activeNode}>
		{#if devices}
			<aside class="devices" aria-label={t('bench.devices')}>
				<h2>{t('bench.devices')}<button type="button" class="close" aria-label={common('actions.close')} onclick={() => devices = false}>×</button></h2>
				<Palette {model} {active} {hits} name={label} {kind} owner={ownerLabel} {choose} />
			</aside>
		{/if}
		<div class="canvas">
			<WorkbenchCanvas bind:this={canvas} {model} {active} hits={hitCards} {grouped} {statuses} {storageKey} {label} {kind} {frameTitle} {select} {clear} {openMenu}>
				{#snippet tools()}
					<label class="search"><span class="sr-only">{t('toolbar.searchLabel')}</span>
						<input type="search" bind:value={query} oninput={() => hitIndex = -1} onkeydown={nextHit} placeholder={t('header.search')} /></label>
					{#if hits}<span role="status">{t('toolbar.matchCount', { count: hits.length })}</span>{/if}
					<button type="button" aria-pressed={devices} onclick={() => { devices = !devices; if (devices && narrow) clear(); }}>{t('bench.devices')}</button>
					<button type="button" aria-pressed={grouped} onclick={() => grouped = !grouped}>{t('bench.groups')}</button>
					<span class="hint">{t('bench.pick')}</span>
				{/snippet}
			</WorkbenchCanvas>
		</div>
		{#if activeNode}
			{@const node = activeNode}
			<aside class="inspector" aria-label={t('bench.inspector')}>
				<h2>{t('bench.inspector')}<button type="button" class="close" aria-label={common('actions.close')} onclick={clear}>×</button></h2>
				<h3>{label(node)}</h3><p>{kind(node)}{node.status ? ` · ${node.status}` : ''}</p>
				{#if ownerLabel(node)}<p>{ownerLabel(node)}</p>{/if}
				{#if node.floating.length}<p>{t('legend.floatingIp')}: {node.floating.join(', ')}</p>{/if}
				{#if mayAct && !menu}<div class="actions">{#each actions as act (act)}
					<button type="button" disabled={busy || !allowed(act, node.status)} onclick={() => action(act)}>{t(`bench.${act}`)}</button>
				{/each}</div>{/if}
				{#if ondetail && ['instance', 'router', 'network', 'lb'].includes(node.kind)}
					<button type="button" onclick={() => ondetail?.(node)}>{common('resource.details')}</button>
				{/if}
				{#if menu}<div class="menu" role="group" aria-label={t('bench.actions')}>
					<button type="button" bind:this={menuButton} onclick={() => { canvas?.center(node.key); closeMenu(); }}>{t('bench.reveal')}</button>
					{#if mayAct}{#each actions as act (act)}
						<button type="button" disabled={busy || !allowed(act, node.status)} onclick={() => action(act)}>{t(`bench.${act}`)}</button>
					{/each}{/if}
					<button type="button" onclick={closeMenu}>{common('actions.cancel')}</button>
				</div>{/if}
				{#if report}<p role="status">{report}</p>{/if}
				{#if rates}<p>{t('bench.observedRate')}: RX {rates.rx_bps.toFixed(0)} · TX {rates.tx_bps.toFixed(0)} bit/s</p>{/if}
				{#if node.kind === 'network' && node.children.length}
					<h4>{t('resource.subnet')}</h4>
					{#each node.children as key (key)}
						{@const child = model.nodes.get(key)!}
						<button type="button" onclick={() => select(child)}>{label(child)} · {child.detail}</button>
					{/each}
				{/if}
				{#if infoLoading}<p role="status">{t('panel.loading')}</p>
				{:else if infoError}<p role="status">{t('bench.unavailable')}</p>
				{:else if info}{#key node.key}<h4>{t('resource.interface')}</h4><PortList policy={info} {data} {traffic} />{/key}{/if}
				{#if node.kind === 'instance' && info?.ports.length}
					<details class="check">
						<summary>{t('bench.check')}</summary>
						<p>{t('bench.configOnly')}</p>
						<label>{t('bench.source')}<select bind:value={aKey}><option value="">—</option>{#each sources as [id, endpoint] (id)}<option value={id}>{endpoint.ip} · {endpoint.port.name || endpoint.port.id}</option>{/each}</select></label>
						<label>{t('bench.peer')}<select bind:value={target}><option value="">—</option>{#each targets as item (item.key)}<option value={item.key}>{label(item)} · {item.id}</option>{/each}</select></label>
						{#if peerLoading}<p role="status">{t('panel.loading')}</p>{:else if peerError}<p role="status">{t('bench.unavailable')}</p>{/if}
						<label>{t('bench.destination')}<select bind:value={bKey}><option value="">—</option>{#each peers as [id, endpoint] (id)}<option value={id}>{endpoint.ip} · {endpoint.port.name || endpoint.port.id}</option>{/each}</select></label>
						<label>{t('bench.protocol')}<select bind:value={protocol}><option value="tcp">TCP</option><option value="udp">UDP</option></select></label>
						<label>{t('bench.destinationPort')}<input type="number" min="1" max="65535" bind:value={service} /></label>
						{#if result}<div aria-live="polite" class="result">
							<strong>{t(`bench.${result.verdict}`)}</strong><p>{t(`bench.${result.path}`)}</p>
							<p>{t('bench.egress')}: {t(`bench.${result.egress}`)} · {t('bench.ingress')}: {t(`bench.${result.ingress}`)}</p>
						</div>{/if}
					</details>
				{/if}
			</aside>
		{/if}
	</div>
</div>

<style>
	/* TopologyFrame 의 남은 높이를 모두 쓴다. 페이지가 아니라 각 패널 안에서만 스크롤한다. */
	.bench { container: bench / inline-size; display: flex; flex: 1 1 0; flex-direction: column; min-width: 0; min-height: 0; font-size: .875rem; }
	.panels { display: flex; flex: 1 1 0; flex-direction: column; min-height: 0; }
	.canvas { display: flex; flex: 1 1 0; flex-direction: column; min-width: 0; min-height: 0; }
	aside { flex: 0 1 46%; order: 2; min-width: 0; overflow: auto; overscroll-behavior: contain; padding: .75rem; border-top: 1px solid var(--color-line); }
	/* 캔버스가 기본 화면이다. 장치 목록과 인스펙터는 필요할 때만 옆(좁으면 아래)에 열린다. */
	@container bench (min-width: 56rem) {
		.panels { flex-direction: row; }
		aside { flex: 0 0 21rem; border-top: 0; border-inline-start: 1px solid var(--color-line); }
		aside.devices { order: 0; flex-basis: 15rem; border-inline-start: 0; border-inline-end: 1px solid var(--color-line); }
	}
	.search { flex: 0 1 15rem; margin: 0; }
	.hint { display: none; color: var(--color-ink-2); font-size: .8125rem; }
	@container bench (min-width: 64rem) { .panels:not(.inspected) .hint { display: block; } }
	.close { float: inline-end; padding: 0 .45rem; }
	.actions { display: flex; flex-wrap: wrap; gap: .3rem; margin: .4rem 0; }
	h2 { font-weight: 650; border-bottom: 1px solid var(--color-line); padding-bottom: .55rem; margin-bottom: .6rem; }
	h3, h4 { font-weight: 650; overflow-wrap: anywhere; margin: .55rem 0 .25rem; }
	p { margin-block: .3rem; color: var(--color-ink-2); overflow-wrap: anywhere; }
	button, select, input { padding: .28rem .45rem; border: 1px solid var(--color-line); background: var(--color-surface-raised); }
	button:disabled { opacity: .45; }
	button:is([aria-pressed='true'], [aria-expanded='true']) { border-color: var(--color-state-info); }
	.menu { display: grid; gap: .2rem; padding: .4rem; border: 1px solid var(--color-line); margin-top: .4rem; }
	.check { border-top: 1px solid var(--color-line); margin-top: .75rem; padding-top: .5rem; }
	summary { cursor: pointer; }
	label { display: grid; margin: .35rem 0; gap: .15rem; }
	select, input { min-width: 0; width: 100%; }
	.result { border-inline-start: 2px solid var(--color-state-info); padding: .35rem; margin-top: .4rem; }
</style>
