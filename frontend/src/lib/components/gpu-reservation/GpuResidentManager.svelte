<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import type { ResidentInstance, ResidentLaneMetrics, ResidentMetricsResponse, ResidentStatus, ResidentPower, ResidentStatusResponse } from '$lib/types/gpuReservation';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { READ_STALE_MS } from '$lib/utils/residentState';
	import ResidentCreatePanel from './create/ResidentCreatePanel.svelte';
	import GpuResidentList from './GpuResidentList.svelte';
	import GpuTutorialStart from './GpuTutorialStart.svelte';
	import PackageRequestQueue from './packages/PackageRequestQueue.svelte';
	import ResidentPackages from './ResidentPackages.svelte';
	import ResidentProtectionOverview from './ResidentProtectionOverview.svelte';
	import ResidentDisconnect from './ResidentDisconnect.svelte';
	import ResidentDisconnectStatus from './ResidentDisconnectStatus.svelte';
	import ResidentRemoval from './ResidentRemoval.svelte';

	interface Props {
		residents: ResidentInstance[];
		canManage: boolean;
		onopendetail?: (id: string) => void;
		onchanged: () => void | Promise<void>;
		managementAccount?: string | null;
		managementPublicKey?: string | null;
		vpnAvailable?: boolean;
		vpnOnlyAvailable?: boolean;
		externalEnabled?: boolean;
		externalSetupCommand?: string | null;
		setupAvailable?: boolean;
	}
	let { residents, canManage, onchanged, onopendetail, managementAccount, managementPublicKey, vpnAvailable = false, vpnOnlyAvailable = false, externalEnabled = false, externalSetupCommand, setupAvailable = false }: Props = $props();

	const BASE = '/api/v1/gpu-reservations';
	const BUSY_POLL_MS = 5000;
	const IDLE_POLL_MS = 20_000;
	const USAGE_WINDOW_MS = 15 * 60_000;
	const id = $props.id();
	const scope = $derived(sessionScopeKey($auth));
	const authorized = $derived(canManage && $authReady && !$logoutInProgress && !$projectSwitching);
	const projects = $derived.by(() => {
		const { availableProjects, projectId, projectName } = $auth;
		if (!projectId || availableProjects.some((project) => project.id === projectId)) return availableProjects;
		return [{ id: projectId, name: projectName || projectId }, ...availableProjects];
	});

	let rows = $state.raw<ResidentStatus[] | null>(null);
	let usage = $state.raw<ReadonlyMap<string, ResidentLaneMetrics>>(new Map());
	let readAt = $state<number | null>(null);
	let readFailed = $state(false);
	let reading = $state(false);
	let now = $state(Date.now());
	let creating = $state(false);
	let removal = $state<ResidentInstance | null>(null);
	let disconnection = $state<ResidentInstance | null>(null);
	/** Seen while their management was ending, and gone from the list now: their result is still to be read. */
	let ended = $state.raw<string[]>([]);
	const leaving = new Set<string>();
	interface Session { controller: AbortController; read: number; timer?: ReturnType<typeof setTimeout> }
	let current: Session | undefined;

	const fresh = $derived(readAt !== null && !readFailed && now - readAt < READ_STALE_MS);
	const time = $derived(new Intl.DateTimeFormat(intlLocale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' }));

	$effect(() => {
		if (!authorized || !scope) return;
		const session: Session = { controller: new AbortController(), read: 0 };
		current = session;
		// Another person or project must never see what was loaded before.
		rows = null;
		usage = new Map();
		readAt = null;
		readFailed = false;
		creating = false;
		removal = null;
		disconnection = null;
		ended = [];
		leaving.clear();
		untrack(() => void refresh());
		const clock = setInterval(() => { now = Date.now(); }, 5000);
		const wake = (): void => { if (document.visibilityState === 'visible') void refresh(); };
		document.addEventListener('visibilitychange', wake);
		return () => {
			session.controller.abort();
			clearTimeout(session.timer);
			clearInterval(clock);
			document.removeEventListener('visibilitychange', wake);
		};
	});

	function busy(row: ResidentStatus): boolean {
		return !['ready', 'error'].includes(row.status) || Boolean(row.resize && !row.resize.result) || row.volumes.working > 0;
	}

	async function refresh(): Promise<void> {
		const session = current;
		const { token, projectId } = $auth;
		if (!session || session.controller.signal.aborted || !token || !projectId) return;
		clearTimeout(session.timer);
		const read = ++session.read;
		const options = { signal: session.controller.signal, refresh: true };
		const live = (): boolean => !session.controller.signal.aborted && read === session.read;
		reading = true;
		const params = new URLSearchParams({ from: new Date(Date.now() - USAGE_WINDOW_MS).toISOString(), to: new Date().toISOString() });
		// Usage is an extra: when it cannot be read the row says so, and the state still shows.
		void api.get<ResidentMetricsResponse>(`${BASE}/resident-metrics?${params}`, token, projectId, options)
			.then((answer) => { if (live()) usage = new Map(answer.lanes.map((lane) => [lane.resident_id, lane])); })
			.catch(() => { if (live()) usage = new Map(); });
		try {
			const answer = await api.get<ResidentStatusResponse>(`${BASE}/resident-instances/status`, token, projectId, options);
			if (!live()) return;
			rows = answer.residents;
			noteEnded(rows);
			readAt = now = Date.now();
			readFailed = false;
		} catch {
			if (live()) readFailed = true;
		} finally {
			if (live()) {
				reading = false;
				session.timer = setTimeout(() => { if (document.visibilityState === 'visible') void refresh(); },
					rows?.some(busy) ? BUSY_POLL_MS : IDLE_POLL_MS);
			}
		}
	}

	function powerChanged(id: string, power: ResidentPower) {
		rows = rows?.map(row => row.resident_id === id ? { ...row, power } : row) ?? null;
		void changed();
	}

	function noteEnded(present: readonly ResidentStatus[]): void {
		const gone = [...leaving].filter((residentId) => !present.some((row) => row.resident_id === residentId));
		for (const residentId of gone) leaving.delete(residentId);
		for (const row of present) if (row.status === 'disconnecting') leaving.add(row.resident_id);
		if (gone.length) ended = [...ended, ...gone];
	}

	async function changed(): Promise<void> {
		await Promise.all([refresh(), onchanged()]);
	}
</script>

{#if canManage}
	<section aria-labelledby={`${id}-title`} aria-busy={reading && rows === null} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{tr('resident.title')}</h2>
				<p class="mt-1 max-w-3xl text-sm text-ink-2">{tr('resident.description')}</p>
			</div>
			<div class="flex flex-wrap items-start gap-2">
				<GpuTutorialStart tour="gpu-resident-create" />
				<span data-tour="gpu-resident-open"><Button variant="primary" disabled={!authorized || !projects.length} onclick={() => { creating = true; }}>{to('list.create')}</Button></span>
			</div>
		</div>
		<ResidentRemoval bind:resident={removal} {projects} onchanged={changed} />
		<ResidentDisconnect bind:resident={disconnection} onchanged={changed} />
		{#if authorized && $auth.token && $auth.projectId}
			{#each ended as residentId (residentId)}
				<ResidentDisconnectStatus {residentId} token={$auth.token} projectId={$auth.projectId} onclose={() => { ended = ended.filter((entry) => entry !== residentId); }} />
			{/each}
		{/if}
		{#if readFailed}
			<Alert tone="warning">
				{readAt === null ? to('list.readFailed') : to('list.readStale', { time: time.format(readAt) })}
				{#snippet actions()}<Button variant="secondary" size="sm" disabled={reading} onclick={() => void refresh()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if rows !== null || !readFailed}
			<div class="min-w-0" data-tour="gpu-resident-list">
				<GpuResidentList {rows} {usage} {projects} {now} {fresh} ondelete={(resident) => { removal = resident; }} ondisconnect={(resident) => { disconnection = resident; }} {onopendetail} powerDisabled={!authorized} onpowerchanged={powerChanged} />
			</div>
		{/if}
		{#if readAt !== null && !readFailed}
			<div class="flex flex-wrap items-center gap-3 text-sm text-ink-2">
				<span class="tabular-nums">{to('list.readAt', { time: time.format(readAt) })}</span>
				<Button variant="subtle" size="sm" disabled={reading} onclick={() => void refresh()}>{tc('autoRefresh.refreshNow')}</Button>
			</div>
		{/if}
		{#if authorized && $auth.token && $auth.projectId}<ResidentProtectionOverview residents={rows ?? residents} {projects} token={$auth.token} projectId={$auth.projectId} />{/if}
	</section>
	{#if authorized && residents.length && $auth.token && $auth.projectId}{#key scope}<PackageRequestQueue token={$auth.token} projectId={$auth.projectId} /><ResidentPackages token={$auth.token} projectId={$auth.projectId} />{/key}{/if}
{/if}

{#if creating && authorized}
	{#key scope}
		<ResidentCreatePanel {projects} projectId={$auth.projectId ?? projects[0]?.id ?? ''} residents={rows ?? residents} {vpnAvailable} {vpnOnlyAvailable} {managementAccount} {managementPublicKey} {externalEnabled} {externalSetupCommand} {setupAvailable}
			onclose={() => { creating = false; }} onaccepted={() => void changed()} ondetail={(residentId) => { creating = false; onopendetail?.(residentId); }} />
	{/key}
{/if}
