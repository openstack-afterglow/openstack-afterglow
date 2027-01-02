<script lang="ts">
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { t as tEvents } from '$lib/i18n/ns/admin-ops';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { untrack } from 'svelte';
	import { auth, authReady } from '$lib/stores/auth';
	import { api } from '$lib/api/client';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceState } from '$lib/utils/experience';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { Alert, PageHeader, PageShell, StatusChip, ResourceToolbar, SectionHeader, StatTile, ToggleGroup } from '$lib/components/ui';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import type { ChartSpec } from '$lib/components/charts/types';

	interface KPI {
		total: number;
		success: number;
		failed: number;
		last_24h: number;
		unique_users: number;
	}

	interface RecentAction {
		id: number;
		created_at: string;
		action: string;
		resource_type: string;
		resource_name: string;
		status: string;
		user_id: string;
		error_message: string | null;
	}

	interface ActivityData {
		range: string;
		kpi: KPI;
		hour_distribution: number[];
		recent_actions: RecentAction[];
		db_status?: 'ok' | 'unavailable';
	}

	let data = $state<ActivityData | null>(null);
	let loading = $state(true);
	let error = $state<string | null>(null);
	let period = $state<'24h' | '7d' | '30d'>('7d');

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	async function fetchData(force = false) {
		if (!token || !projectId) return;
		const experience = force ? beginExperienceAction('activity', 'refresh', 'page') : beginExperienceLoad('activity', 'page');
		loading = !data;
		error = null;
		if (loading) experienceState(experience, 'loading');
		try {
			const res = await api.withExperience(experience).get<ActivityData>(`/api/v1/dashboard/activity?range=${period}`, token, projectId, { refresh: force });
			data = res;
		} catch (e) {
			error = e instanceof Error ? e.message : t('activity.loadFailed');
		} finally {
			loading = false;
			experienceState(experience, error && !data ? 'error' : data?.db_status === 'unavailable' ? 'error' : (data?.recent_actions?.length ?? 0) === 0 ? 'empty' : 'ready');
			void experienceApplied(experience);
		}
	}

	const ar = createAutoRefresh(fetchData, {
		storageKey: 'dashboard-activity',
		defaultActive: true,
		defaultInterval: 30,
		invokeOnMount: false,
	});

	$effect(() => {
		const pid = $auth.projectId;
		const ready = $authReady;
		void [token, projectId, period];
		if (!pid || !ready) return;
		untrack(() => fetchData());
	});

	// Derived KPI values
	const kpi = $derived(data?.kpi ?? { total: 0, success: 0, failed: 0, last_24h: 0, unique_users: 0 });
	const terminalTotal = $derived(kpi.success + kpi.failed);
	const successRate = $derived(terminalTotal > 0 ? Math.round((kpi.success / terminalTotal) * 100) : '—');
	const hourDist = $derived(data?.hour_distribution ?? []);
	const recentActions = $derived(data?.recent_actions ?? []);
	function resultLabel(status: string): string {
		return status === 'success' ? t('activity.success') : status === 'failed' ? t('activity.failure') : status === 'started' ? tEvents('events.started') : status === 'observed' ? tEvents('events.observed') : status;
	}

	const hourSpec = $derived<ChartSpec>({
		kind: 'bar',
		data: hourDist.map((value, hour) => ({ hour: String(hour).padStart(2, '0'), events: value })),
		xKey: 'hour',
		series: [{ key: 'events', label: t('activity.distribution'), color: 'var(--color-chart-1)' }],
		domain: [0, Math.max(1, ...hourDist)],
		formatValue: value => value.toLocaleString(intlLocale()),
	});

	function formatHour(created_at: string): string {
		try {
			const d = new Date(created_at);
			return d.toLocaleTimeString(intlLocale(), { hour: '2-digit', minute: '2-digit', hour12: false });
		} catch {
			return '—';
		}
	}

	type ActionBadgeStyle = {
		bg: string;
		text: string;
	};

	// 리소스 종류는 운영 상태가 아니다. 다섯 가지 상태 톤을 카테고리 라벨에 쓰면 감사 로그가
	// 건강 상태 열처럼 읽힌다. 파괴적 동작 하나만 danger 를 유지하고 나머지는 중립이다.
	function actionBadgeStyle(action: string): ActionBadgeStyle {
		if (action.startsWith('instance.delete')) {
			return { bg: 'color-mix(in oklab, var(--color-state-danger) 14%, transparent)', text: 'var(--color-state-danger-text)' };
		}
		return { bg: 'color-mix(in oklab, var(--color-ink-2) 14%, transparent)', text: 'var(--color-ink-2)' };
	}

	const PERIOD_LABELS: Record<string, string> = { '24h': '24h', '7d': '7d', '30d': '30d' };

	const observationView0 = createObservationView(() => (recentActions), () => ([{ key: 'time', label: t('activity.time'), value: row => row.created_at }, { key: 'action', label: t('activity.action'), value: row => row.action }, { key: 'resource', label: t('activity.resource'), value: row => row.resource_type }, { key: 'target', label: t('activity.target'), value: row => row.resource_name }, { key: 'status', label: t('activity.result'), value: row => row.status }]));
</script>

{#snippet auditState()}
	{#if loading && !data}
		<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('activity.title') })} />
	{:else if error && !data}
		<Alert tone="danger">{error}</Alert>
	{:else if recentActions.length === 0}
<div class="mt-6 text-center text-sm text-[var(--color-ink-2)] py-6">{t('activity.empty')}</div>
	{:else}<p class="text-sm text-ink-2" role="status">{tl('table.noMatches')}</p>
	{/if}
{/snippet}


<PageShell class="flex flex-col gap-5">
	<PageHeader breadcrumb={t('activity.breadcrumb')} title={t('activity.title')} subtitle={t('activity.subtitle')} />
	<ResourceToolbar label={t('activity.toolbar')}>
		{#snippet filters()}
			<ToggleGroup
				value={period}
				options={[
					{ value: '24h', label: PERIOD_LABELS['24h'] },
					{ value: '7d', label: PERIOD_LABELS['7d'] },
					{ value: '30d', label: PERIOD_LABELS['30d'] },
				]}
				onchange={(next) => { period = next as typeof period; }}
				ariaLabel={t('activity.period')}
			/>
		{/snippet}
		{#snippet actions()}
			<button
				type="button"
				onclick={() => { ar.active = !ar.active; }}
				class="min-h-8 rounded-md border border-line-2 px-3 text-xs font-medium text-ink-2 transition-colors hover:bg-surface-selected hover:text-ink-0"
				aria-pressed={ar.active}
			>{t(ar.active ? 'activity.autoRefreshOn' : 'activity.autoRefreshOff')}</button>
		{/snippet}
	</ResourceToolbar>

	{#if data || (!loading && !error)}
		{#if data?.db_status === 'unavailable'}
			<Alert tone="warning">{t('activity.dbUnavailable')}</Alert>
		{/if}
		<!-- KPI Tiles -->
		<div class="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 lg:grid-cols-5">
			<StatTile label={t('activity.today')} value={kpi.total} accent="neutral" flat />
			<StatTile label={t('activity.failed')} value={kpi.failed} unit="/ {terminalTotal}" accent="rose" flat />
			<StatTile label={t('activity.last24Hours')} value={kpi.last_24h} unit={t('activity.events', { count: kpi.last_24h })} accent="neutral" flat />
			<StatTile label={t('activity.activeUsers')} value={kpi.unique_users} accent="neutral" flat />
			<StatTile label={t('activity.successRate')} value={successRate} unit="%" accent="emerald" flat />
		</div>

		<!-- Hour Distribution Card -->
		<div class="bg-surface-base border border-line rounded-lg p-5">
			<SectionHeader title={t('activity.distribution')} meta={t('activity.hourly')} />
			<BklitChart spec={hourSpec} height={180} label={t('activity.distribution')} class="mt-4" />
		</div>
	{/if}

		<!-- Audit Log Table -->
		<div class="bg-surface-base border border-line rounded-lg p-5">
			<SectionHeader title={t('activity.audit')} meta={t('activity.recent')} />
				<ObservationTable model={observationView0} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable class="mt-4">{#snippet cards()}{#if !tableView.rows.length}{@render auditState()}{/if}{#each tableView.rows as action (action.id)}<CompactResourceCard>
					<div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">{action.resource_name}</h3><StatusChip status={action.status} label={resultLabel(action.status)} /></div><p class="text-xs font-mono">{action.action}</p><p class="text-xs text-ink-2">{formatHour(action.created_at)}</p>
					{#snippet details()}<p class="text-xs">{t('activity.resource')}: {action.resource_type}</p>{/snippet}
				</CompactResourceCard>{/each}{/snippet}
				<div class="mt-4 overflow-x-auto">
					<table class="w-full text-sm">
						<thead>
							<tr class="text-xs uppercase tracking-wide text-[var(--color-ink-2)] border-b border-line">
								<TableColumnHeader view={tableView} columnKey="time" />
								<TableColumnHeader view={tableView} columnKey="action" />
								<TableColumnHeader view={tableView} columnKey="resource" />
								<TableColumnHeader view={tableView} columnKey="target" />
								<TableColumnHeader view={tableView} columnKey="status" />
							</tr>
						</thead>
						<tbody class="motion-stagger divide-y divide-line/60">
							{#if !tableView.rows.length}<TablePlaceholderRow colspan={5}>{@render auditState()}</TablePlaceholderRow>{/if}
							{#each tableView.rows as action (action.id)}
								{@const badge = actionBadgeStyle(action.action)}
								<tr class="hover:bg-surface-sunken/30 transition-colors">
									<td class="py-2.5 pr-4 text-[var(--color-ink-2)] text-xs tabular-nums whitespace-nowrap">
										{formatHour(action.created_at)}
									</td>
									<td class="py-2.5 pr-4">
										<span
											class="font-mono text-xs px-2 py-0.5 rounded"
											style="background: {badge.bg}; color: {badge.text};"
										>{action.action}</span>
									</td>
									<td class="py-2.5 pr-4 text-[var(--color-ink-2)] text-xs">{action.resource_type}</td>
									<td class="py-2.5 pr-4 text-[var(--color-ink-0)] text-xs">{action.resource_name}</td>
									<td class="py-2.5">
										<StatusChip status={action.status} label={resultLabel(action.status)} />
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				</ResponsiveTable>
{/snippet}
</ObservationTable>
		</div>
</PageShell>

