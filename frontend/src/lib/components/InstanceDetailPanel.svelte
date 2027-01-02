<script lang="ts">
	import ReservationGuestTools from '$lib/components/gpu-reservation/ReservationGuestTools.svelte';
	import PhysicalPathSection from '$lib/components/physical/PhysicalPathSection.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { auth, canWrite } from '$lib/stores/auth';
	import { goto } from '$app/navigation';
	import { api } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
	import { Alert, Button, Modal } from '$lib/components/ui';
	import { createInstanceDetailController, provideInstanceDetailController, type InstanceDetailController } from '$lib/stores/instanceDetailController.svelte';
	import { mobileViewport } from '$lib/utils/mobileViewport';
	import { RESIZABLE_STATUSES } from '$lib/utils/instanceStatus';
	import InstanceHeader from '$lib/components/instance/InstanceHeader.svelte';
	import InfoSection from '$lib/components/instance/InfoSection.svelte';
	import MetricsPanel from '$lib/components/instance/MetricsPanel.svelte';
	import ConsoleSection from '$lib/components/instance/ConsoleSection.svelte';
	import NetworkSection from '$lib/components/instance/NetworkSection.svelte';
	import VolumesSection from '$lib/components/instance/VolumesSection.svelte';
	import UsageScheduleSection from '$lib/components/instance/UsageScheduleSection.svelte';
	import UsageExpiryNotice from '$lib/components/instance/UsageExpiryNotice.svelte';
	import { createInstanceUsageController } from '$lib/stores/instanceUsageController.svelte';
	import MigrateModal from '$lib/components/instance/MigrateModal.svelte';
	import PasswordModal from '$lib/components/instance/PasswordModal.svelte';
	import RenameModal from '$lib/components/instance/RenameModal.svelte';
	import ResizeModal from '$lib/components/instance/ResizeModal.svelte';
	import EvacuateModal from '$lib/components/admin/instances/EvacuateModal.svelte';
	import { t } from '$lib/i18n/ns/instance';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { t as tu } from '$lib/i18n/ns/usage-schedule';
	import RichText from '$lib/i18n/RichText.svelte';

	interface Props {
		instanceId: string;
		onClose?: () => void;
		onUpdated?: () => void;
		adminProjectId?: string | null;
		adminMode?: boolean;
		showHost?: boolean;
	}

	let { instanceId, onClose, onUpdated, adminProjectId = null, adminMode = false, showHost = false }: Props = $props();
	// Controller construction may synchronously read its options. Keep the owner
	// snapshot independent of the controller until its first native detail arrives.
	let nativeOwner = $state<{ instanceId: string; projectId: string } | null>(null);
	const effectiveProjectId: string | undefined = $derived(adminMode
		? adminProjectId || (nativeOwner?.instanceId === instanceId ? nativeOwner.projectId : undefined)
		: $auth.projectId ?? undefined);

	const s: InstanceDetailController = createInstanceDetailController({
		instanceId: () => instanceId,
		effectiveProjectId: () => effectiveProjectId,
		adminMode: () => adminMode,
		onUpdated: () => onUpdated?.(),
		onDelete: () => {
			if (onClose) onClose();
			else goto('/dashboard/compute/instances');
		},
	});

	provideInstanceDetailController(s);
	$effect(() => {
		const selectedId = instanceId;
		const loadedId = s.instance?.id;
		const loadedProjectId = s.instance?.project_id;
		untrack(() => {
			if (loadedId === selectedId && loadedProjectId) {
				if (nativeOwner?.instanceId !== selectedId || nativeOwner.projectId !== loadedProjectId) {
					nativeOwner = { instanceId: selectedId, projectId: loadedProjectId };
				}
			} else if (nativeOwner !== null) {
				nativeOwner = null;
			}
		});
	});

	// The usage schedule belongs to this exact native instance and its owning project.
	const usageOwnerReady = $derived(!!effectiveProjectId && !!$auth.token && s.instance?.id === instanceId
		&& s.instance.project_id === effectiveProjectId);
	const usage = createInstanceUsageController({
		instanceId: () => instanceId,
		projectId: () => usageOwnerReady ? effectiveProjectId : undefined,
		adminMode: () => adminMode,
		canWrite: () => $canWrite,
		extensionOnly: () => s.waygateLocked,
		onUpdated: () => onUpdated?.(),
	});
	let showUsageModal = $state(false);
	const canOpenUsage = $derived(usageOwnerReady && $canWrite && !!usage.schedule);
	// Usage reminders link to #usage-schedule: open the extension dialog once for that instance.
	let usageHashHandled = '';
	$effect(() => {
		if (canOpenUsage && usageHashHandled !== instanceId && window.location.hash === '#usage-schedule') {
			usageHashHandled = instanceId;
			showUsageModal = true;
		}
	});
	$effect(() => {
		if (!canOpenUsage) showUsageModal = false;
	});

	// Modal control
	let showMigrateModal = $state(false);
	let migrateType = $state<'live' | 'cold'>('live');
	let showPasswordModal = $state(false);
	let showResizeModal = $state(false);
	let resizePreselectFlavorId = $state('');
	let showEvacuateModal = $state(false);
	const canShowResize = $derived(
		$canWrite && !!$auth.token && !!s.instance && s.instance.id === instanceId
		&& !!s.instance.project_id && s.instance.project_id === effectiveProjectId
		&& RESIZABLE_STATUSES.has(s.instance.status) && !s.loading && !s.actioning && !s.deleting && !s.waygateLocked
	);
	const canOpenResize = $derived(canShowResize && !s.resizeLoading);
	$effect(() => {
		if (!canShowResize) showResizeModal = false;
	});

	// 리소스 사용량 권장 상태
	interface FlavorSnippet { id: string; name: string; display_name?: string | null; vcpus: number; ram: number; disk: number }
	interface SummaryRec {
		underutilized: boolean;
		reason: string | null;
		current_flavor: FlavorSnippet | null;
		suggested_flavor: FlavorSnippet | null;
	}
	let recommendation = $state<SummaryRec | null>(null);
	let summaryCpuAvg = $state<number | null>(null);
	let summaryMemAvg = $state<number | null>(null);
	let summaryGeneration = 0;
	let summaryAuthEpoch = $state(0);
	let summaryOwner = $state('');
	const unsubscribeSummaryAuth = auth.subscribe(() => { summaryAuthEpoch += 1; });
	onDestroy(() => { unsubscribeSummaryAuth(); summaryGeneration += 1; });

	async function loadSummary(iid: string, projectId: string | undefined) {
		const token = $auth.token;
		if (!token) return;
		const generation = ++summaryGeneration;
		const requestAdminMode = adminMode;
		const authEpoch = summaryAuthEpoch;
		try {
			const resp = await api.get<{
				monitoring_available: boolean;
				stats: Record<string, { min: number | null; avg: number | null; max: number | null }>;
				recommendation: SummaryRec | null;
			}>(`/api/v1/${requestAdminMode ? 'admin/' : ''}instances/${iid}/metrics-summary?range=7d`, token, requestAdminMode ? $auth.projectId ?? undefined : projectId);
			if (generation !== summaryGeneration || authEpoch !== summaryAuthEpoch || instanceId !== iid || $auth.token !== token
				|| adminMode !== requestAdminMode || effectiveProjectId !== projectId) return;
			if (resp.monitoring_available) {
				summaryOwner = `${authEpoch}:${projectId}:${iid}`;
				recommendation = resp.recommendation;
				summaryCpuAvg = resp.stats.cpu?.avg ?? null;
				summaryMemAvg = resp.stats.memory?.avg ?? null;
			}
		} catch {
			// Monitoring unavailable: no measured recommendation.
		}
	}

	$effect(() => {
		const id = instanceId;
		const token = $auth.token;
		const projectId = effectiveProjectId;
		void adminMode;
		void summaryAuthEpoch;
		showPasswordModal = false;
		showResizeModal = false;
		resizePreselectFlavorId = '';
		recommendation = null;
		summaryCpuAvg = null;
		summaryMemAvg = null;
		summaryGeneration++;
		if (!id || !token) return;
		untrack(() => {
			void s.fetchInstance(id);
			void loadSummary(id, projectId);
		});
	});

	async function openMigrateModal(type: 'live' | 'cold') {
		migrateType = type;
		s.migrateError = '';
		showMigrateModal = true;
		await s.loadMigrateHosts(type);
	}

	function openPasswordModal() {
		if (s.canChangePassword && !s.passwordPrecheckLoading && s.passwordPrecheck?.supported && s.instance?.status === 'ACTIVE') {
			showPasswordModal = true;
		}
	}

	async function openResizeModal(preselectId?: string) {
		if (!canOpenResize) return;
		s.resizeError = '';
		resizePreselectFlavorId = preselectId ?? '';
		showResizeModal = true;
		await s.loadResizeFlavors();
	}

	function openEvacuateModal() {
		showEvacuateModal = true;
	}

	// Mobile (<768px): once the header renders, its name row owns the refresh control so the
	// instance name stays at the top of the slide-over and page.
	const headerOwnsRefresh = $derived(mobileViewport.current && !s.error && !!s.instance);
</script>

{#snippet refreshControl()}
	<AutoRefreshControl
		bind:active={s.detailPollAr.active}
		bind:intervalSeconds={s.detailPollAr.intervalSeconds}
		intervalOptions={s.detailPollAr.intervalOptions}
		refreshing={s.refreshing}
		onManualRefresh={() => {
			void s.manualRefresh();
			if (usageOwnerReady && !showUsageModal) void usage.refresh();
		}}
	/>
{/snippet}

<!-- 최초 로딩은 패널 남은 높이 전체를 잔광 장면으로 채운다. -->
<div class="{onClose && !(s.loading && !s.instance) ? 'p-4 @md/panel:p-8' : ''} min-h-full {s.loading && !s.instance ? 'flex flex-col' : ''} motion-fade" aria-busy={s.loading && !s.instance}>
	{#if !(headerOwnsRefresh && onClose)}
	<div class="mb-6 flex items-center justify-between {onClose && s.loading && !s.instance ? 'px-8' : ''}">
		<!-- SlidePanel 안(onClose 전달)에서는 닫기를 SlidePanel 이 그린다(`[data-slide-panel-close]`).
		     여기서 또 그리면 헤더에 닫기 컨트롤이 두 개 보인다. 단독 라우트에서만 목록 백링크를 둔다. -->
		{#if !onClose}
			<a href="/dashboard/compute/instances" class="text-ink-2 hover:text-ink-1 text-sm transition-colors">
				{t('panel.backToInstances')}
			</a>
		{/if}
		{#if !headerOwnsRefresh}{@render refreshControl()}{/if}
	</div>
	{/if}

	{#if s.error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">
			{s.error}
		</div>
	{:else if s.loading && !s.instance}
		<LoadingState variant="surface" />
	{:else if s.instance}
		{#if s.refreshError}
			<Alert tone="warning" class="mb-4">{s.refreshError}</Alert>
		{/if}
		<InstanceHeader
			canMutate={$canWrite}
			adminProjectId={adminMode ? s.instance.project_id ?? adminProjectId : null}
			onOpenMigrateModal={openMigrateModal}
			onOpenPasswordModal={openPasswordModal}
			onOpenResizeModal={openResizeModal}
			onOpenEvacuateModal={openEvacuateModal}
			onOpenUsageModal={canOpenUsage ? () => { showUsageModal = true; } : undefined}
			refresh={headerOwnsRefresh ? refreshControl : undefined}
		/>

		{#if usageOwnerReady && !usage.error && usage.schedule?.state === 'active'}
			<UsageExpiryNotice
				expiresAt={usage.schedule.expires_at}
				action={usage.schedule.expiry_action}
				onExtend={canOpenUsage && !usage.loading && !usage.saving ? () => { showUsageModal = true; } : undefined}
			/>
		{/if}

		{#if s.instance.status === 'SHUTOFF'}
			<Alert tone="warning" class="mb-4">{t('panel.stoppedQuotaWarning')}</Alert>
		{/if}

		{#if $canWrite && summaryOwner === `${summaryAuthEpoch}:${effectiveProjectId}:${instanceId}` && (s.instance.status === 'ACTIVE' || s.instance.status === 'SHUTOFF') && recommendation?.underutilized}
			<div class="bg-surface-selected/40 border border-action-warm text-warm-text rounded-lg px-4 py-3 text-sm mb-4 flex items-center justify-between gap-4">
				<span>
					{#snippet cpuUsage(text: string)}
						{#if summaryCpuAvg != null}<AnimatedNumber value={summaryCpuAvg} format={(value) => value.toFixed(1)} />{:else}{text}{/if}
					{/snippet}
					{#snippet memoryUsage(text: string)}
						{#if summaryMemAvg != null}<AnimatedNumber value={summaryMemAvg} format={(value) => value.toFixed(1)} />{:else}{text}{/if}
					{/snippet}
					<RichText segments={t.rich('panel.lowUsage', { cpu: summaryCpuAvg ?? '—', memory: summaryMemAvg ?? '—' })} tags={{ cpu: cpuUsage, memory: memoryUsage }} />
					{#if recommendation.suggested_flavor}
						<RichText segments={t.rich('panel.suggestedResize', { flavor: adminMode ? recommendation.suggested_flavor.display_name ?? recommendation.suggested_flavor.name : consumerFlavorLabel(recommendation.suggested_flavor) })} classes={{ strong: 'text-warm-text' }} />
					{:else}
						{t('panel.smallerResize')}
					{/if}
				</span>
				<Button onclick={() => openResizeModal(recommendation?.suggested_flavor?.id)} disabled={!canOpenResize} title={s.waygateLocked ? t('waygate.managedNote') : undefined} variant="outline" size="sm" class="shrink-0">
					{t('panel.resize')}
				</Button>
			</div>
		{/if}

		{#if s.instance.guest_tools}
			<dl class="mb-4 rounded-lg border border-line bg-surface-base p-4">
				<ReservationGuestTools tools={s.instance.guest_tools} />
			</dl>
		{/if}
		<InfoSection {showHost} {adminMode} usageSchedule={usageOwnerReady ? usage.schedule : null} />
		{#if usageOwnerReady && usage.error && !showUsageModal}
			<!-- A failed read must not hide that this instance may still be shelved or deleted on expiry. -->
			<Alert tone="danger" class="mb-4">
				<span>{usage.error}</span>
				<Button variant="secondary" size="sm" class="ml-2" disabled={usage.loading} onclick={() => void usage.refresh()}>{tu('refresh')}</Button>
			</Alert>
		{/if}
		{#if effectiveProjectId && s.instance.id === instanceId && s.instance.project_id === effectiveProjectId && $auth.token}
		<div class="bg-surface-base border border-line rounded-lg p-6 mb-4">
			<h2 class="text-ink-0 text-[15px] font-semibold mb-4">{t('panel.monitoring')}</h2>
			<MetricsPanel
				embedded
				{instanceId}
				projectId={effectiveProjectId}
				{adminMode}
				isGpu={(s.instance.flavor_name ?? '').toLowerCase().startsWith('gpu.')}
			/>
		</div>
		{/if}
		<ConsoleSection />
		<NetworkSection />
		<PhysicalPathSection kind="instance" id={instanceId} />
		<VolumesSection />
	{/if}
</div>

<Modal open={showUsageModal} dismissible={!usage.saving} labelledBy="usage-schedule-title" onClose={() => { showUsageModal = false; }}>
	<UsageScheduleSection controller={usage} {adminMode} canWrite={$canWrite} waygateLocked={s.waygateLocked} onClose={() => { showUsageModal = false; }} />
</Modal>
{#if showMigrateModal}
	<MigrateModal type={migrateType} onClose={() => { showMigrateModal = false; }} />
{/if}
{#if showPasswordModal && s.canChangePassword}
	<PasswordModal onClose={() => { showPasswordModal = false; }} />
{/if}
{#if s.renameOpen && s.canRename}
	<RenameModal />
{/if}
{#if showResizeModal && canShowResize}
	<ResizeModal {adminMode} preselectFlavorId={resizePreselectFlavorId} onClose={() => { showResizeModal = false; }} />
{/if}
{#if showEvacuateModal && s.instance}
	<EvacuateModal
		serverId={s.instance.id}
		serverName={s.instance.name}
		currentHost={s.instance.host}
		onClose={() => { showEvacuateModal = false; }}
		onEvacuated={() => { showEvacuateModal = false; s.manualRefresh(); }}
	/>
{/if}
