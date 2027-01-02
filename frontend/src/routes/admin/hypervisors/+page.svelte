<script lang="ts">
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { onDestroy, onMount, untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import { formatNumber } from '$lib/utils/format';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import HostTable from '$lib/components/admin/hypervisors/HostTable.svelte';
	import HostProviderControl from '$lib/components/admin/hypervisors/HostProviderControl.svelte';
	import HostProviderSummary from '$lib/components/admin/hypervisors/HostProviderSummary.svelte';
	import { createHostProviders } from '$lib/components/admin/hypervisors/hostProviders.svelte';
	import HostSourceStrip from '$lib/components/admin/hypervisors/HostSourceStrip.svelte';
	import { createHostObservations } from '$lib/components/admin/hypervisors/hostObservations.svelte';
	import { joinHosts, type HostSources, type HypervisorRow, type SourceState } from '$lib/components/admin/hypervisors/hostInventory';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import InstanceDetailPanel from '$lib/components/InstanceDetailPanel.svelte';
	import { invalidateInstanceDetailSelection } from '$lib/stores/instanceDetailController.svelte';
	import HypervisorDetailPanel from '$lib/components/admin/hypervisors/HypervisorDetailPanel.svelte';
	import type { HypervisorDetail } from '$lib/components/admin/hypervisors/HypervisorDetailPanel.svelte';
	import type { HostRelocationResult, RelocationProgress } from '$lib/components/admin/hypervisors/HypervisorDetailPanel.svelte';
	import HypervisorMigrateModal from '$lib/components/admin/hypervisors/HypervisorMigrateModal.svelte';
	import type { GpuResponse } from '$lib/types/gpu';
	import type { HostSensorsResponse } from '$lib/types/hostSensors';
	import { t } from '$lib/i18n/ns/admin-compute';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { hasValidRemovalReview, isVerifiedRemoval } from '$lib/components/admin/hypervisors/removal';
	import type { RemovalInspection, RemovalApproval, RemovalResult } from '$lib/components/admin/hypervisors/removal';

	let hypervisors = $state<HypervisorRow[]>([]);
	let gpuData = $state<GpuResponse | null>(null);
	let gpuFailed = $state(false);
	let sensorData = $state<HostSensorsResponse | null>(null);
	let sensorsFailed = $state(false);
	let hasLoaded = $state(false);
	let refreshing = $state(true);
	let manualRefresh = $state(false);
	let clock = $state(Date.now());

	let selectedDetail = $state<HypervisorDetail | null>(null);
	let detailLoading = $state(false);
	let selectedId = $state<string | null>(null);
	let actionPending = $state(false);
	let actionError = $state('');
	let relocationResult = $state<HostRelocationResult | null>(null);
	let relocationProgress = $state<Record<string, RelocationProgress>>({});
	let progressTimer: ReturnType<typeof setTimeout> | null = null;
	let progressGeneration = 0;
	const PROGRESS_FIRST_MS = 3_000;
	const PROGRESS_INTERVAL_MS = 5_000;
	const PROGRESS_WINDOW_MS = 15 * 60_000;
	const PROGRESS_TERMINAL = new Set(['completed', 'failed', 'needs_confirm']);

	function stopProgress() {
		progressGeneration += 1;
		if (progressTimer) clearTimeout(progressTimer);
		progressTimer = null;
		relocationProgress = {};
	}

	// Nova accepting a request is not completion: re-read each requested server until it lands.
	function trackProgress(result: HostRelocationResult, context: ReturnType<typeof hostContext>) {
		stopProgress();
		const ids = result.items.filter(item => item.outcome === 'requested').map(item => item.id);
		if (ids.length === 0) return;
		const generation = progressGeneration;
		const selection = selectionGeneration;
		const alive = () => generation === progressGeneration && context.hvId === selectedId && selection === selectionGeneration;
		const deadline = Date.now() + PROGRESS_WINDOW_MS;
		const query = new URLSearchParams({ source_host: result.source_host });
		if (result.requested_at) query.set('since', result.requested_at);
		for (const id of ids) query.append('ids', id);
		const poll = async () => {
			if (!alive()) return;
			try {
				const read = await api.get<{ items: Record<string, RelocationProgress> }>(`/api/v1/admin/relocation-progress?${query}`, context.token, context.projectId);
				if (!alive()) return;
				relocationProgress = read.items;
				if (ids.every(id => PROGRESS_TERMINAL.has(read.items[id]?.phase))) return;
			} catch {
				// A failed read keeps the last observation; the next poll retries.
			}
			if (alive() && Date.now() < deadline) progressTimer = setTimeout(poll, PROGRESS_INTERVAL_MS);
		};
		progressTimer = setTimeout(poll, PROGRESS_FIRST_MS);
	}
	onDestroy(stopProgress);
	let inspection = $state<RemovalInspection | null>(null);
	let removalResult = $state<RemovalResult | null>(null);
	let removalNotice = $state('');
	let approvalRevision = $state(0);
	let invalidReason = $state('');
	let detailError = $state('');
	let listFailed = $state(false);
	let listRequest = 0;
	let detailRequest = 0;
	let actionRequest = 0;
	let selectionGeneration = 0;
	let reviewGeneration = 0;
	let observedScope: string | undefined;

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const scopeKey = $derived(JSON.stringify([$auth.userId ?? null, projectId ?? null, Boolean(token)]));

	function invalidateApproval(message: string) {
		if (inspection) inspection = { ...inspection, review_token: null };
		invalidReason = message;
		approvalRevision += 1;
		reviewGeneration += 1;
	}

	function clearHost() {
		selectionGeneration += 1;
		detailRequest += 1;
		invalidateApproval('');
		selectedId = null;
		selectedDetail = null;
		detailLoading = false;
		detailError = '';
		actionError = '';
		relocationResult = null;
		stopProgress();
		inspection = null;
		removalResult = null;
		removalNotice = '';
	}

	function closeHost() { if (!actionPending) clearHost(); }

	function metadataSignature(detail: HypervisorDetail): string {
		return JSON.stringify([
			detail.id, detail.hypervisor_hostname, detail.service_id, detail.service_host,
			detail.state, detail.status, detail.service_state, detail.service_updated_at,
			detail.forced_down, detail.disabled_reason, detail.running_vms,
			detail.servers.map(({ id, name, status, project_id }) => [id, name, status, project_id]).toSorted((a, b) => a[0].localeCompare(b[0])),
		]);
	}

	$effect(() => {
		const currentScope = scopeKey;
		if (observedScope === undefined) { observedScope = currentScope; return; }
		if (observedScope === currentScope) return;
		observedScope = currentScope;
		untrack(() => {
			clearHost();
			actionRequest += 1;
			actionPending = false;
			hypervisors = [];
			gpuData = null;
			gpuFailed = false;
			sensorData = null;
			sensorsFailed = false;
			hasLoaded = false;
			listFailed = false;
			selectedInstanceId = null;
			selectedProjectId = null;
			showMigrateModal = false;
			void load();
		});
	});

	$effect(() => {
		if (!inspection?.review_token) return;
		const expires = Date.parse(inspection.expires_at ?? '');
		const revision = reviewGeneration;
		const expire = () => {
			if (revision === reviewGeneration) invalidateApproval(t('hypervisors.page.removal.approvalExpired'));
		};
		if (!Number.isFinite(expires) || expires <= Date.now()) { untrack(expire); return; }
		const timer = setTimeout(expire, expires - Date.now());
		return () => clearTimeout(timer);
	});

	/** Each source settles on its own, so the first answer is shown without waiting for the slower one. */
	async function load(fresh = false): Promise<boolean> {
		const request = ++listRequest;
		const scope = scopeKey;
		const current = () => request === listRequest && scope === scopeKey;
		refreshing = true;
		const [listed] = await Promise.all([
			api.get<HypervisorRow[]>('/api/v1/admin/hypervisors', token, projectId, { refresh: fresh }).then(
				(rows) => {
					if (!current()) return false;
					hypervisors = rows;
					clock = Date.now();
					hasLoaded = true;
					listFailed = false;
					return true;
				},
				() => { if (current()) listFailed = true; return false; }),
			api.get<GpuResponse>('/api/v1/admin/gpu-hosts', token, projectId, { refresh: fresh }).then(
				(data) => { if (current()) { gpuData = data; gpuFailed = false; } },
				// The last inventory stays, marked as a previous value; an empty one would read as "no GPUs".
				() => { if (current()) gpuFailed = true; }),
			api.get<HostSensorsResponse>('/api/v1/admin/host-sensors', token, projectId, { refresh: fresh }).then(
				(data) => { if (current()) { sensorData = data; sensorsFailed = false; } },
				() => { if (current()) sensorsFailed = true; }),
		]);
		if (!current()) return false;
		refreshing = false;
		return listed;
	}

	/** Allocation is polled at least every 60 seconds and cached briefly: 5 minutes means it stopped updating. */
	const ALLOCATION_STALE_MS = 5 * 60_000;
	const allocationAt = $derived(hypervisors.map((row) => row.collected_at).find(Boolean) ?? null);
	const tooOld = (value: string | null | undefined) => Boolean(value && clock - Date.parse(value) > ALLOCATION_STALE_MS);
	const allocationState = $derived<SourceState>(listFailed ? 'failed' : !hasLoaded ? 'loading' : tooOld(allocationAt) ? 'stale' : 'current');
	const gpuState = $derived<SourceState>(gpuFailed ? 'failed' : !gpuData ? 'loading' : tooOld(gpuData.collected_at) ? 'stale' : gpuData.unread_hosts?.length ? 'partial' : 'current');
	const sensorState = $derived<SourceState>(sensorsFailed ? 'failed' : !sensorData ? 'loading' : tooOld(sensorData.collected_at) ? 'stale' : Object.values(sensorData.sources).includes(false) ? 'partial' : 'current');
	const gpuTypes = $derived(gpuData?.gpu_types ?? []);

	async function loadDetail(hvId: string, reset = true): Promise<boolean> {
		if (reset) {
			clearHost();
			selectedId = hvId;
			detailLoading = true;
		}
		const scope = scopeKey;
		const selection = selectionGeneration;
		const request = ++detailRequest;
		const current = () => selectedId === hvId && selection === selectionGeneration && request === detailRequest && scope === scopeKey;
		try {
			const next = await api.get<HypervisorDetail>(`/api/v1/admin/hypervisors/${hvId}`, token, projectId, { refresh: true });
			if (!current()) return false;
			if (next.id !== hvId) throw new Error(t('hypervisors.page.detailIdMismatch'));
			if (selectedDetail && metadataSignature(selectedDetail) !== metadataSignature(next)) {
				invalidateApproval(t('hypervisors.page.removal.metadataChanged'));
			}
			selectedDetail = next;
			detailError = '';
			return true;
		} catch (e) {
			if (!current()) return false;
			detailError = e instanceof Error ? e.message : t('hypervisors.page.detailFailed');
			invalidateApproval(t('hypervisors.page.removal.detailUnverified'));
			return false;
		} finally {
			if (current()) detailLoading = false;
		}
	}

	async function refreshViews(manual = false): Promise<boolean> {
		if (actionPending) return false;
		if (manual && selectedId) invalidateApproval(t('hypervisors.page.removal.refreshReset'));
		const hvId = selectedId;
		if (manual) manualRefresh = true;
		try {
			const [listOk, detailOk] = await Promise.all([load(manual), hvId ? loadDetail(hvId, false) : Promise.resolve(true), manual ? observations.refresh() : undefined, providers.refresh(manual)]);
			return listOk && detailOk;
		} finally { if (manual) manualRefresh = false; }
	}

	async function refreshHost(hvId: string) {
		const scope = scopeKey;
		const selection = selectionGeneration;
		const [listOk, detailOk] = await Promise.all([load(true), loadDetail(hvId, false)]);
		if (scope === scopeKey && selection === selectionGeneration && (!listOk || !detailOk)) actionError = t('hypervisors.page.refreshFailed');
	}

	function hostContext() {
		const hvId = selectedDetail!.id;
		const scope = scopeKey;
		const generation = selectionGeneration;
		const action = ++actionRequest;
		return { hvId, token, projectId, action, current: () => hvId === selectedId && scope === scopeKey && generation === selectionGeneration && action === actionRequest };
	}

	async function checkRemoval(): Promise<void> {
		if (actionPending || !selectedDetail) return;
		const context = hostContext();
		invalidateApproval(t('hypervisors.page.removal.checkInProgress'));
		const generation = reviewGeneration;
		actionPending = true;
		actionError = '';
		try {
			const response = await api.post<RemovalInspection>(`/api/v1/admin/hypervisors/${context.hvId}/removal-check`, {}, context.token, context.projectId);
			if (!context.current() || generation !== reviewGeneration) return;
			if (response.report.hypervisor_id !== context.hvId || response.report.hostname !== selectedDetail?.hypervisor_hostname) {
				throw new Error(t('hypervisors.page.removal.checkHostMismatch'));
			}
			inspection = response;
			invalidReason = '';
			approvalRevision += 1;
		} catch (e) {
			if (!context.current() || generation !== reviewGeneration) return;
			actionError = e instanceof Error ? e.message : t('hypervisors.page.removal.checkFailed');
			invalidateApproval(t('hypervisors.page.removal.checkFailedReapprove'));
		} finally {
			if (context.action === actionRequest) actionPending = false;
		}
	}

	async function removeHost(approval: RemovalApproval): Promise<void> {
		if (actionPending || !selectedDetail || !inspection) return;
		if (!hasValidRemovalReview(inspection, Date.now())) {
			invalidateApproval(t('hypervisors.page.removal.approvalInvalid'));
			return;
		}
		if (invalidReason || approval.review_token !== inspection.review_token ||
			approval.confirm_hostname !== inspection.report.hostname || !approval.reason.trim() ||
			approval.reviewed_metadata !== true || approval.compute_stopped !== true) return;
		const context = hostContext();
		const report = inspection.report;
		invalidateApproval(t('hypervisors.page.removal.approvalUsed'));
		actionPending = true;
		actionError = '';
		try {
			const response = await api.post<RemovalResult>(`/api/v1/admin/hypervisors/${context.hvId}/remove`, { ...approval, reason: approval.reason.trim() }, context.token, context.projectId);
			if (!context.current()) return;
			if (response.hypervisor_id !== context.hvId || response.hostname !== report.hostname || response.service_id !== report.service.id) {
				throw new Error(t('hypervisors.page.removal.resultMismatch'));
			}
			removalResult = response;
			if (isVerifiedRemoval(response)) {
				clearHost();
				removalNotice = t('hypervisors.page.removal.verifiedNotice', { host: response.hostname });
				await load(true);
			}
		} catch (e) {
			if (!context.current()) return;
			actionError = e instanceof Error ? e.message : t('hypervisors.page.removal.removeFailed');
			invalidateApproval(t('hypervisors.page.removal.removeFailedReapprove'));
		} finally {
			if (context.action === actionRequest) actionPending = false;
		}
	}

	async function scheduleHost(enabled: boolean, reason?: string): Promise<boolean> {
		if (actionPending || !selectedDetail || (!enabled && !reason?.trim())) return false;
		const context = hostContext();
		invalidateApproval(t('hypervisors.page.removal.scheduleRequested'));
		actionPending = true;
		actionError = '';
		relocationResult = null;
		stopProgress();
		try {
			await api.put(`/api/v1/admin/hypervisors/${context.hvId}/service`, enabled ? { status: 'enabled' } : { status: 'disabled', reason: reason!.trim() }, context.token, context.projectId);
			if (!context.current()) return false;
			await refreshHost(context.hvId);
			return true;
		} catch (e) {
			if (context.current()) actionError = e instanceof Error ? e.message : t('hypervisors.page.scheduleFailed');
			return false;
		} finally {
			if (context.action === actionRequest) actionPending = false;
		}
	}

	async function relocateHost(mode: 'migrate' | 'evacuate', fenced: boolean): Promise<boolean> {
		if (actionPending || !selectedDetail || selectedDetail.servers.length === 0 ||
			(mode === 'migrate' && (selectedDetail.state !== 'up' || selectedDetail.status !== 'disabled')) ||
			(mode === 'evacuate' && (selectedDetail.state !== 'down' || !fenced))) return false;
		const context = hostContext();
		invalidateApproval(t('hypervisors.page.removal.relocateRequested'));
		actionPending = true;
		actionError = '';
		relocationResult = null;
		stopProgress();
		try {
			const response = await api.post<HostRelocationResult>(`/api/v1/admin/hypervisors/${context.hvId}/relocate`, mode === 'evacuate' ? { mode, fenced: true } : { mode }, context.token, context.projectId);
			if (!context.current()) return false;
			relocationResult = response;
			trackProgress(response, context);
			await refreshHost(context.hvId);
			return true;
		} catch (e) {
			if (context.current()) actionError = e instanceof Error ? e.message : t('hypervisors.page.relocateFailed');
			return false;
		} finally {
			if (context.action === actionRequest) actionPending = false;
		}
	}


	let selectedInstanceId = $state<string | null>(null);
	let selectedProjectId = $state<string | null>(null);

	function openInstanceDetail(id: string, pid: string) { invalidateInstanceDetailSelection(); selectedInstanceId = id; selectedProjectId = pid; }
	function closeInstanceDetail() { invalidateInstanceDetailSelection(); selectedInstanceId = null; selectedProjectId = null; }

	let showMigrateModal = $state(false);
	let migrateContext = $state({ serverId: '', serverName: '', type: 'live' as 'live' | 'cold' });

	function openMigrate(id: string, name: string, type: 'live' | 'cold') {
		if (actionPending) return;
		invalidateApproval(t('hypervisors.page.removal.migrateStarted'));
		migrateContext = { serverId: id, serverName: name, type };
		showMigrateModal = true;
	}

	const ar = createAutoRefresh(async () => { await refreshViews(); }, {
		storageKey: 'admin-hypervisors',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 30,
		intervalOptions: [15, 30, 60]
	});

	const providers = createHostProviders();
	const observations = createHostObservations(() => ar.active);
	const sources = $derived<HostSources>({
		allocation: allocationState,
		allocationKnown: hasLoaded,
		gpu: { data: gpuData, failed: gpuFailed, state: gpuState },
		sensors: { data: sensorData, state: sensorState },
		observation: observations.state,
		verified: observations.verified,
	});
	const hosts = $derived(joinHosts(hypervisors, observations.hosts, {
		allocation: allocationState === 'current', observation: observations.verified,
	}));

	// The previous host count holds the table's height until both sources answer.
	const HOST_COUNT_KEY = 'admin-hypervisors.hostCount';
	let expectedHosts = $state(6);
	try {
		const saved = Number(localStorage.getItem(HOST_COUNT_KEY));
		if (Number.isInteger(saved) && saved > 0) expectedHosts = Math.min(saved, 128);
	} catch { /* Storage can be blocked; the default height is used. */ }
	$effect(() => {
		if (!hosts.length || allocationState !== 'current' || !observations.verified) return;
		try { localStorage.setItem(HOST_COUNT_KEY, String(hosts.length)); } catch { /* Optional. */ }
	});

	onMount(() => {
		void load();
		const timer = setInterval(() => { clock = Date.now(); }, 15_000);
		return () => clearInterval(timer);
	});
</script>

<PageShell class="flex h-full min-h-0">
<div class="flex-1 min-w-0 overflow-auto">
	<PageHeader breadcrumb={t('hypervisors.page.breadcrumb')} title={t('hypervisors.page.title')}>
		{#snippet actions()}
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={refreshing || manualRefresh}
				onManualRefresh={() => refreshViews(true)}
			/>
		{/snippet}
	</PageHeader>
	{#if removalNotice}<Alert tone="success" title={t('hypervisors.page.removal.verifiedTitle')}>{removalNotice}</Alert>{/if}

	<HostSourceStrip {sources} times={{ allocation: allocationAt, gpu: gpuData?.collected_at ?? null, observation: observations.snapshot?.collected_at ?? null, sensors: sensorData?.collected_at ?? null }} snapshot={observations.snapshot} paused={!ar.active} />
	<!-- One line that scrolls sideways: GPU models that arrive later must not push the table down. -->
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<div class="gpu-totals" role="group" aria-label={t('hostTable.gpuTotals')} tabindex="0">
		<span>{t('hostTable.gpuTotals')}</span>
		{#if gpuData}
			{#if gpuState !== 'current'}<span class="text-state-warning-text">{t(`hostTable.sourceState.${gpuState}`)}</span>{/if}
			{#each gpuTypes as type (type.device_name)}
				<span class="text-ink-1">{type.device_name} <span class="tabular-nums">{formatNumber(type.used)}/{formatNumber(type.total)}</span></span>
			{:else}{#if gpuState === 'current'}<span>{t('hostTable.gpuNone')}</span>{/if}{/each}
		{:else}<span>{t(gpuFailed ? 'hostTable.sourceState.failed' : 'hostTable.sourceState.loading')}</span>{/if}
	</div>
	<HostProviderSummary {providers} {hypervisors} gpu={sources.gpu} ready={hasLoaded} />
	<details class="host-help">
		<summary>{t('hostTable.help')}</summary>
		<div>
			<p>{t('hostTable.explain')}</p>
			<p>{t('hostHealth.evidence')}</p>
			<p>{t('hostHealth.trendNote')}</p>
			<p>{t('hostSensors.help')}</p>
			<p>{t('hostHealth.cadence')}</p>
		</div>
	</details>
	{#key scopeKey}
		<HostTable rows={hosts} {sources} {providers} expectedRows={expectedHosts} {selectedId} onSelect={(id) => { if (!actionPending) void loadDetail(id); }} />
	{/key}
</div>

{#if selectedId !== null}
	{#key selectedId}
	<SlidePanel onClose={closeHost} width="w-full md:w-[32rem] max-w-full" resizable={false} storageKey="slidePanel.admin-hypervisors.host-detail" ariaLabel={t('hypervisors.page.hostDetailLabel')}>
	<HostProviderControl {providers} hostId={selectedId} />
	<HypervisorDetailPanel
		inspection={inspection}
		removalResult={removalResult}
		{approvalRevision}
		{invalidReason}
		{detailError}
		onCheckRemoval={checkRemoval}
		onRemove={removeHost}
		detail={selectedDetail}
		loading={detailLoading}
		gpus={gpuData?.aggregated_hosts?.find((host) => host.name === selectedDetail?.hypervisor_hostname)?.gpus ?? []}
		pending={actionPending}
		error={actionError}
		result={relocationResult}
		progress={relocationProgress}
		onSchedule={scheduleHost}
		onRelocate={relocateHost}
		onMigrate={openMigrate}
		onOpenDetail={openInstanceDetail}
	/>
	</SlidePanel>
	{/key}
{/if}
</PageShell>

{#if selectedInstanceId}
	<SlidePanel onClose={closeInstanceDetail} ariaLabel={t('hypervisors.page.instanceDetailLabel')}>
		<InstanceDetailPanel instanceId={selectedInstanceId} adminMode={true} adminProjectId={selectedProjectId} onClose={closeInstanceDetail} showHost={true} />
	</SlidePanel>
{/if}

{#if showMigrateModal}
	<HypervisorMigrateModal
		bind:open={showMigrateModal}
		serverId={migrateContext.serverId}
		serverName={migrateContext.serverName}
		type={migrateContext.type}
		onMigrated={() => selectedDetail && loadDetail(selectedDetail.id, false)}
	/>
{/if}

<style>
	.gpu-totals { display: flex; gap: 1rem; height: 2rem; align-items: center; overflow-x: auto; overflow-y: hidden; white-space: nowrap; font-size: 0.75rem; color: var(--color-ink-2); scrollbar-width: thin; }
	.gpu-totals:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.host-help { font-size: 0.75rem; color: var(--color-ink-2); }
	.host-help > summary { width: fit-content; min-height: 2rem; line-height: 2rem; cursor: pointer; }
	.host-help > div { display: grid; gap: 0.5rem; max-width: 60rem; padding-block: 0.25rem 0.75rem; }
	@media (pointer: coarse) { .host-help > summary { min-height: 2.75rem; line-height: 2.75rem; } }
</style>
