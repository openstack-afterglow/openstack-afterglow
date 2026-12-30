<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { auth } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { t } from '$lib/i18n/ns/instance-traffic';
	import InstanceTraffic from '$lib/components/network-traffic/InstanceTraffic.svelte';
	import TrafficNodes from '$lib/components/network-traffic/TrafficNodes.svelte';
	import { Alert, Button, Card, EmptyState, Field, LoadingState, PageHeader, PageShell, SearchSelect, TextInput, ToggleGroup } from '$lib/components/ui';
	import type { TrafficNodeState, TrafficReports, TrafficSection, TrafficTargets, TrafficView } from '$lib/types/networkTraffic';
	import { fullTime } from '$lib/utils/networkTraffic';

	const base = '/api/v1/admin/network-traffic';
	const owner = $derived(sessionScopeKey($auth));
	const allowed = $derived(!!$auth.token && $auth.isSystemAdmin);
	const get = <T,>(path: string) => api.get<T>(base + path, $auth.token ?? undefined, $auth.projectId ?? undefined);

	let targets = $state<TrafficTargets | null>(null);
	let targetsError = $state<unknown>(null);
	let nodes = $state<TrafficNodeState[] | null>(null);
	let nodesError = $state(false);
	let nodeActionFailed = $state(false);
	let busyNode = $state('');
	let scope = $state<TrafficView['scope']>('all');
	let targetId = $state('');
	let reason = $state('');
	let opening = $state(false);
	let openFailed = $state(false);
	let expired = $state(false);
	let view = $state<TrafficView | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function loadTargets() {
		targetsError = null;
		try { targets = await get<TrafficTargets>('/targets'); } catch (error) { targetsError = error; }
	}
	async function loadNodes() {
		nodesError = false;
		try { nodes = (await get<{ items: TrafficNodeState[] }>('/nodes')).items; } catch { nodesError = true; }
	}
	$effect(() => {
		void owner;
		if (!allowed) return;
		untrack(() => { closeView(); targets = null; nodes = null; void loadTargets(); void loadNodes(); });
	});
	onDestroy(() => clearTimeout(timer));

	const options = $derived((scope === 'project' ? targets?.projects ?? [] : scope === 'network' ? targets?.networks ?? [] : targets?.instances ?? []).map(one => ({ value: one.id, label: one.name, description: one.id })));
	const ready = $derived(reason.trim().length >= 5 && (scope === 'all' || !!targetId) && !opening);

	function closeView() { clearTimeout(timer); view = null; }
	function expire() { closeView(); expired = true; }

	async function openView(event: SubmitEvent) {
		event.preventDefault();
		if (!ready) return;
		opening = true;
		openFailed = expired = false;
		try {
			const opened = await api.post<TrafficView>('/api/v1/admin/network-traffic/views', { scope, target_id: scope === 'all' ? null : targetId, reason: reason.trim() }, $auth.token ?? undefined, $auth.projectId ?? undefined);
			view = opened;
			reason = '';
			timer = setTimeout(expire, Math.max(0, opened.expires_at * 1000 - Date.now()));
		} catch { openFailed = true; } finally { opening = false; }
	}
	const seen = $derived.by((): TrafficTargets | null => {
		if (!targets || !view) return null;
		const { scope: kind, target_id: id } = view;
		const instances = targets.instances.filter(one => kind === 'all' || (kind === 'project' ? one.project_id === id : kind === 'instance' ? one.id === id : one.network_ids.includes(id ?? '')));
		const used = new Set(instances.flatMap(one => one.network_ids));
		return { instances, networks: targets.networks.filter(one => (kind === 'network' ? one.id === id : used.has(one.id))) };
	});
	async function read<K extends TrafficSection>(section: K, query: string) {
		try { return await get<TrafficReports[K]>(`/views/${view?.view_id}/report/${section}?${query}`); } catch (error) {
			if (error instanceof ApiError && error.message.includes('network_traffic_view_expired')) expire();
			throw error;
		}
	}
	async function pause(node: TrafficNodeState) {
		busyNode = node.host_id;
		nodeActionFailed = false;
		try {
			await api.put(`/api/v1/admin/network-traffic/nodes/${encodeURIComponent(node.host_id)}/paused`, { paused: !node.paused }, $auth.token ?? undefined, $auth.projectId ?? undefined);
			await loadNodes();
		} catch { nodeActionFailed = true; } finally { busyNode = ''; }
	}
	const disabled = $derived(targetsError instanceof ApiError && targetsError.message.includes('network_traffic_disabled'));
	const scopes = $derived([{ value: 'all', label: t('admin.scopeAll') }, { value: 'project', label: t('admin.scopeProject') }, { value: 'network', label: t('admin.scopeNetwork') }, { value: 'instance', label: t('admin.scopeInstance') }]);
</script>

<svelte:head><title>{t('admin.title')}</title></svelte:head>

<PageShell wide>
	<PageHeader breadcrumb={t('breadcrumb')} title={t('admin.title')} subtitle={t('admin.description')}>
		{#snippet actions()}
			{#if view}<span class="until">{t('admin.until', { time: fullTime(view.expires_at), count: view.projects })}</span><Button size="sm" variant="secondary" onclick={closeView}>{t('admin.close')}</Button>{/if}
		{/snippet}
	</PageHeader>
	{#if disabled}
		<Card><EmptyState headline={t('page.disabled')} /></Card>
	{:else if view && seen}
		{#key view.view_id}<InstanceTraffic owner={view.view_id} targets={seen} {read} />{/key}
	{:else}
		<div class="stack">
			<Card class="open-card">
				{#if expired}<Alert tone="warning" class="mb-3">{t('admin.expired')}</Alert>{/if}
				{#if openFailed}<Alert tone="danger" class="mb-3">{t('admin.openFailed')}</Alert>{/if}
				{#if targetsError}
					<Alert tone="danger">{t('state.failed')}{#snippet actions()}<Button size="sm" variant="secondary" onclick={loadTargets}>{t('action.retry')}</Button>{/snippet}</Alert>
				{:else if !targets}<LoadingState variant="section" label={t('admin.scope')} />
				{:else}
					<form onsubmit={openView} data-tour="instance-traffic-admin-open">
						<div class="scope"><span id="traffic-scope">{t('admin.scope')}</span><ToggleGroup value={scope} options={scopes} ariaLabel={t('admin.scope')} onchange={value => { scope = value as TrafficView['scope']; targetId = ''; }} /></div>
						{#if scope !== 'all'}<Field label={t('admin.target')} for="traffic-target" class="target" required><SearchSelect id="traffic-target" value={targetId} {options} ariaLabel={t('admin.target')} onchange={value => { targetId = value; }} /></Field>{/if}
						<Field label={t('admin.reason')} for="traffic-reason" help={t('admin.reasonHelp')} class="reason" required><TextInput id="traffic-reason" bind:value={reason} maxlength={300} /></Field>
						<Button type="submit" disabled={!ready} ariaBusy={opening}>{t('admin.open')}</Button>
					</form>
				{/if}
			</Card>
			<TrafficNodes {nodes} failed={nodesError} actionFailed={nodeActionFailed} busy={busyNode} onretry={loadNodes} onpause={pause} />
		</div>
	{/if}
</PageShell>

<style>
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75rem; }
	.stack :global(.open-card) { overflow: visible; }
	form { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0.75rem 1rem; }
	form > :global(button) { margin-top: 1.5rem; }
	.scope { display: grid; gap: 0.375rem; font-size: var(--type-support); color: var(--color-ink-1); }
	form :global(.target) { flex: 1 1 14rem; min-width: 0; }
	form :global(.reason) { flex: 2 1 18rem; min-width: 0; }
	.until { margin-right: 0.75rem; font-size: var(--type-support); color: var(--color-ink-2); }
	@media (max-width: 767px) { form > :global(*) { flex: 1 1 100%; } form > :global(button) { margin-top: 0; } .until { display: block; margin: 0 0 0.25rem; } }
</style>
