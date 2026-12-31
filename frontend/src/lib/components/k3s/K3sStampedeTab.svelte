<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/drover';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import type { StampedeStatus } from '$lib/types/k3s';
	import { useK3sClusterDetailController } from '$lib/stores/k3sClusterDetailController.svelte';

	const s = useK3sClusterDetailController();
	const token = $derived($auth.token ?? undefined);
	const projectId = $derived(s.projectId);
	const clusterId = $derived(s.cluster?.id ?? '');

	interface StampedeEvent {
		id: number;
		created_at: string | null;
		action: string;
		status: string;
		nodegroup_id: string | null;
		extra: Record<string, unknown>;
	}

	let events = $state<StampedeEvent[]>([]);
	let status = $state<StampedeStatus | null>(null);
	let statusLoading = $state(false);
	let eventsLoading = $state(false);
	let statusError = $state('');
	let eventsError = $state('');
	const loading = $derived(statusLoading || eventsLoading);
	let revision = 0;

	$effect(() => {
		const cluster = clusterId;
		untrack(() => {
			status = null;
			events = [];
			if (cluster) load();
			else revision++;
		});
		return () => { revision++; };
	});

	/** Node groups and events settle on their own; a failed refresh keeps the last read of that part. */
	function load() {
		const pending = ++revision;
		void loadStatus(pending);
		void loadEvents(pending);
	}
	async function loadStatus(pending: number) {
		statusLoading = true;
		statusError = '';
		try {
			const next = await api.get<StampedeStatus>(`/api/v1/k3s/clusters/${clusterId}/stampede`, token, projectId);
			if (pending === revision) status = next;
		} catch (cause) {
			if (pending !== revision) return;
			if (accessLost(cause)) status = null;
			statusError = t('stampede.loadFailed');
		} finally {
			if (pending === revision) statusLoading = false;
		}
	}
	async function loadEvents(pending: number) {
		eventsLoading = true;
		eventsError = '';
		try {
			const next = await api.get<StampedeEvent[]>(`/api/v1/k3s/clusters/${clusterId}/stampede/events?limit=100`, token, projectId);
			if (pending === revision) events = next;
		} catch (cause) {
			if (pending !== revision) return;
			if (accessLost(cause)) events = [];
			eventsError = t('stampede.loadFailed');
		} finally {
			if (pending === revision) eventsLoading = false;
		}
	}
	function accessLost(cause: unknown): boolean {
		return cause instanceof ApiError && [401, 403, 404].includes(cause.status);
	}

	function formatResource(value: unknown, kind: 'cpu' | 'memory' | 'gpu'): string {
		const n = Number(value ?? 0);
		if (kind === 'cpu') return `${Math.round(n)}m`;
		if (kind === 'memory') return `${Math.round(n / 1024 / 1024)}Mi`;
		return `${n}`;
	}

	function actionIcon(action: string): string {
		if (action === 'scale_up') return '▲';
		if (action === 'scale_down') return '▼';
		if (action === 'blocked') return '!';
		return '●';
	}

	function actionColor(action: string, status: string): string {
		if (status === 'failed') return 'text-red-400';
		if (action === 'blocked') return 'text-warm-text';
		if (action === 'scale_up') return 'text-green-400';
		if (action === 'scale_down') return 'text-yellow-400';
		return 'text-ink-2';
	}

	function actionLabel(action: string, status: string): string {
		if (action === 'scale_up') return t('stampede.scaleUp', { status });
		if (action === 'scale_down') return t('stampede.scaleDown', { status });
		if (action === 'blocked') return t('stampede.scaleBlocked');
		return action;
	}

	function formatTime(iso: string | null): string {
		if (!iso) return '-';
		const d = new Date(iso);
		return d.toLocaleString(intlLocale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
	}

	function extraSummary(action: string, extra: Record<string, unknown>): string {
		if (action === 'scale_up') {
			const count = extra.add_count as number | undefined;
			const flavor = extra.flavor_name as string | undefined;
			const ready = (extra.ready_nodes as string[] | undefined)?.length;
			if (ready !== undefined) return t('stampede.nodesReady', { ready, count: String(count), flavor: flavor ?? '' });
			return flavor
				? t('stampede.nodesRequestedFlavor', { count: count ?? '', flavor })
				: t('stampede.nodesRequested', { count: count ?? '' });
		}
		if (action === 'scale_down') {
			const node = extra.node_name as string | undefined;
			const removed = extra.removed_count as number | undefined;
			if (removed !== undefined) return t('stampede.nodesRemoved', { count: removed });
			return node ?? '';
		}
		if (action === 'blocked') {
			const reason = extra.reason as string | undefined;
			const pod = extra.pod as { namespace?: string; name?: string } | undefined;
			return pod?.name
				? t('stampede.blockedPod', { reason: reason ?? t('stampede.blockedFallback'), namespace: pod.namespace ?? 'default', name: pod.name })
				: reason ?? t('stampede.blockedFallback');
		}
		return '';
	}
	const tableState = s.tableState('stampede-events');
	const columns = $derived<TableColumn<StampedeEvent>[]>([
		{ key: 'action', label: tc('table.type'), value: row => row.action },
		{ key: 'status', label: tc('table.status'), value: row => row.status },
		{ key: 'nodegroup', label: tc('table.source'), value: row => row.nodegroup_id },
		{ key: 'created_at', label: t('nodes.createdAt'), value: row => row.created_at ? Date.parse(row.created_at) : null },
		{ key: 'description', label: tc('table.description'), value: row => extraSummary(row.action, row.extra) || null },
	]);
	const view = createTableView({ rows: () => events, columns: () => columns, state: tableState.state });
	const nodegroupState = s.tableState('stampede-nodegroups');
	const nodegroupColumns = $derived<TableColumn<StampedeStatus['nodegroups'][number]>[]>([
		{ key: 'name', label: tc('table.name'), value: row => row.name },
		{ key: 'id', label: 'ID', value: row => row.id },
		{ key: 'role', label: tc('table.type'), value: row => row.role },
	]);
	const nodegroupView = createTableView({ rows: () => status?.nodegroups ?? [], columns: () => nodegroupColumns, state: nodegroupState.state });
</script>

<div class="bg-surface-base border border-line rounded-xl p-4">
	<TableControls view={nodegroupView} compact />
	{#if statusLoading && !status}<LoadingState variant="control" label={t('stampede.fetching')} class="mb-4 py-2 text-xs" />{/if}
	{#if statusError}<div class="mb-4 text-xs text-state-danger-text" role="alert">{statusError}</div>{/if}
	{#if status?.nodegroups?.length}
		<div class="grid gap-2 mb-4 md:grid-cols-2">
			{#each nodegroupView.rows as ng (ng.id)}
				<div class="rounded-lg border border-line bg-surface-canvas/40 p-3">
					<div class="flex items-center justify-between gap-2">
						<div class="text-sm font-medium text-ink-1">{ng.name}</div>
						<div class="flex items-center gap-1">
							{#if Number((ng.capacity?.allocatable as Record<string, unknown> | undefined)?.gpu ?? 0) > 0}
								<span class="rounded border border-emerald-700/50 bg-emerald-900/30 px-1.5 py-0.5 text-xs text-emerald-300">GPU</span>
							{/if}
							{#if ng.in_flight}
								<LoadingState variant="control" label={t('stampede.inFlight', { count: ng.in_flight })} class="text-xs" />
							{/if}
						</div>
					</div>
					<div class="mt-2 grid grid-cols-3 gap-2 text-xs">
						<div class="rounded bg-surface-base p-2">
							<div class="text-ink-2">{t('stampede.cpuFree')}</div>
							<div class="text-ink-1">{formatResource((ng.capacity?.free as Record<string, unknown> | undefined)?.cpu_m, 'cpu')}</div>
						</div>
						<div class="rounded bg-surface-base p-2">
							<div class="text-ink-2">{t('stampede.memoryFree')}</div>
							<div class="text-ink-1">{formatResource((ng.capacity?.free as Record<string, unknown> | undefined)?.memory_bytes, 'memory')}</div>
						</div>
						<div class="rounded bg-surface-base p-2">
							<div class="text-ink-2">{t('stampede.gpuFree')}</div>
							<div class="text-ink-1">{formatResource((ng.capacity?.free as Record<string, unknown> | undefined)?.gpu, 'gpu')}</div>
						</div>
					</div>
					{#if ng.pending_assignments?.length}
						<div class="mt-2 text-xs text-warm-text">{t('stampede.pending', { pods: ng.pending_assignments.map(p => `${p.namespace ?? 'default'}/${p.name}`).join(', ') })}</div>
					{/if}
					{#if ng.blocked_reasons?.length}
						<div class="mt-2 text-xs text-warm-text">{t('stampede.blocked', { reasons: ng.blocked_reasons.map(b => `${b.reason}: ${b.namespace ?? 'default'}/${b.name}`).join(', ') })}</div>
					{/if}
					{#if ng.last_blocked_reason}
						<div class="mt-2 text-xs text-warm-text">{t('stampede.lastBlocked', { reason: ng.last_blocked_reason })}</div>
					{/if}
				</div>
			{/each}
		</div>
	{/if}

	<div class="flex items-center justify-between mb-4">
		<h3 class="text-xs text-ink-2 uppercase tracking-wide">{t('stampede.title')}</h3>
		<button onclick={load} disabled={loading}
			class="text-xs text-ink-2 hover:text-ink-2 transition-colors disabled:opacity-50">
			{#if loading}<LoadingState variant="control" label={t('stampede.loading')} />{:else}{t('stampede.refresh')}{/if}
		</button>
	</div>

	<TableControls {view} compact />
	<p class="text-xs text-ink-2">{tc('table.loadedScope')}</p>
	{#if eventsError}<div class="py-2 text-xs text-state-danger-text" role="alert">{eventsError}</div>{/if}
	{#if eventsError && events.length === 0}
		<!-- The error above is the state of this list. -->
	{:else if eventsLoading && events.length === 0}
		<LoadingState variant="control" label={t('stampede.fetching')} class="py-2 text-xs" />
	{:else if events.length === 0}
		<div class="text-xs text-ink-2 py-4 text-center">
			<div class="text-2xl mb-2">⚡</div>
			<div>{t('stampede.empty')}</div>
			<div class="text-ink-2 mt-1">{t('stampede.emptyHelp')}</div>
		</div>
	{:else}
		<div class="space-y-0.5">
			{#each view.rows as ev (ev.id)}
				<div class="flex items-start gap-3 py-2 border-b border-line/60 last:border-b-0">
					<span class="text-sm mt-0.5 {actionColor(ev.action, ev.status)} w-4 text-center flex-shrink-0">
						{actionIcon(ev.action)}
					</span>
					<div class="flex-1 min-w-0">
						<div class="flex items-center gap-2 flex-wrap">
							<span class="text-xs font-medium {actionColor(ev.action, ev.status)}">
								{actionLabel(ev.action, ev.status)}
							</span>
							{#if ev.nodegroup_id}
								<span class="text-xs text-ink-2 font-mono truncate max-w-40">{ev.nodegroup_id.slice(0, 8)}…</span>
							{/if}
							{#if ev.status === 'failed'}
								<span class="text-xs bg-red-900/40 text-red-400 border border-red-800/40 rounded px-1.5 py-0.5">{t('stampede.failed')}</span>
							{/if}
						</div>
						{#if extraSummary(ev.action, ev.extra)}
							<div class="text-xs text-ink-2 mt-0.5">{extraSummary(ev.action, ev.extra)}</div>
						{/if}
					</div>
					<span class="text-xs text-ink-2 flex-shrink-0 tabular-nums">{formatTime(ev.created_at)}</span>
				</div>
			{/each}
		</div>
	{/if}
</div>
