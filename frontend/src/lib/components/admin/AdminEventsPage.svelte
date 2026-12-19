<script lang="ts">
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import { createObservationView, nativeObservationFilter, observationOptions } from '$lib/components/admin/observation/observationView.svelte';
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import type { TableOption } from '$lib/utils/tableView.svelte';
	import { coalesceReload } from '$lib/utils/coalesceReload';
	import { onDestroy, untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { get } from 'svelte/store';
	import { adminInventoryScope, setAdminInventoryScope } from '$lib/stores/adminInventoryScope';
	import { api, ApiError } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { Alert, Button, Card, Field, PageHeader, PageShell, Pill, SelectInput, TableShell, TextInput } from '$lib/components/ui';
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import { t } from '$lib/i18n/ns/admin-ops';
	import { t as common } from '$lib/i18n/ns/common';
	import { t as tLogin } from '$lib/i18n/ns/login-monitoring';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { interactionAuditHealth } from '$lib/utils/interactionAudit';
	import ExperienceReplayPanel from './ExperienceReplayPanel.svelte';
	import { siteConfig } from '$lib/config/site';

	interface EventRecord {
		id: number;
		created_at: string;
		project_id: string;
		user_id: string;
		username: string;
		service: string | null;
		page?: string | null;
		source: string;
		resource_type: string;
		resource_id: string | null;
		resource_name: string | null;
		action: string;
		status: string;
		error_message: string | null;
		request_id?: string | null;
		external_id?: string | null;
		event_type?: string | null;
		http_status?: number | null;
		// Only these explicit, backend-sanitized metadata fields may reach the UI.
		extra?: {
			error_type?: string | null; error_code?: string | number | null;
			method?: string | null; route?: string | null; stage?: string | null; duration_ms?: number | null;
			auth_method?: 'password' | 'federated' | null;
			control?: string | null; ordinal?: number | null; destination?: string | null; interaction_id?: string | null;
			severity?: string | null; logger?: string | null; function?: string | null; line?: number | null;
		} | null;
	}
	interface FailureGroup { key: string | null; total: number; failed: number }
	interface EventStats {
		total: number; success: number; failed: number; started: number; observed?: number;
		by_service: FailureGroup[]; by_project: FailureGroup[]; by_action: FailureGroup[]; by_page: FailureGroup[];
	}
	type Dimension = 'by_service' | 'by_project' | 'by_action' | 'by_page';
	const dimensions: { key: Dimension; labelKey: Parameters<typeof t>[0] }[] = [
		{ key: 'by_service', labelKey: 'events.failuresByService' },
		{ key: 'by_project', labelKey: 'events.failuresByProject' },
		{ key: 'by_action', labelKey: 'events.failuresByAction' },
		{ key: 'by_page', labelKey: 'events.failuresByPage' },
	];
	const limit = 50;
	const eventDate = $derived(new Intl.DateTimeFormat(intlLocale(), { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', timeZoneName: 'short' }));
	const base = '/api/v1/admin/events';

	let range = $state('7d');
	let service = $state('');
	let user = $state('');
	let username = $state('');
	let pageFilter = $state('');
	let resource = $state('');
	let resourceId = $state('');
	let action = $state('');
	let status = $state('');
	let source = $state('');
	let requestId = $state('');
	let interactionId = $state('');
	let applied = $state('');
	let events = $state<EventRecord[]>([]);
	let cursor = $state<number | null>(null);
	let loading = $state(false);
	let moreLoading = $state(false);
	let listError = $state<string | null>(null);
	let stats = $state<EventStats | null>(null);
	let statsLoading = $state(false);
	let statsError = $state<string | null>(null);
	let selected = $state<EventRecord | null>(null);
	let detailLoading = $state(false);
	let detailError = $state<string | null>(null);
	let timeline = $state<EventRecord[]>([]);
	let timelineLoading = $state(false);
	let timelineError = $state<string | null>(null);
	const timelineView = createObservationView(() => timeline, () => [
		{ key: 'time', label: t('events.time'), value: row => row.created_at },
		{ key: 'source', label: t('events.source'), value: row => row.source },
		{ key: 'action', label: t('events.action'), value: row => row.action },
		{ key: 'status', label: t('events.status'), value: row => row.status },
		{ key: 'route', label: t('events.route'), value: row => row.extra?.route ?? row.page },
	]);
	const visibleTimeline = $derived(timelineView.view.rows);
	let generation = 0;
	let detailGeneration = 0;
	let authorityRevision = $state(0);
	let authorityKey = '';
	const changed = () => {
		const key = JSON.stringify([get(auth), get(adminInventoryScope)]);
		if (key === authorityKey) return;
		authorityKey = key;
		++generation; ++detailGeneration;
		events = []; stats = null; cursor = null; selected = null;
		timeline = []; timelineError = null; timelineLoading = false;
		++authorityRevision;
	};
	const subscriptions = [auth.subscribe(changed), adminInventoryScope.subscribe(changed)];

	function query(): string {
		const now = new Date();
		const params = new URLSearchParams({ from_at: new Date(now.getTime() - Number.parseInt(range, 10) * 86_400_000).toISOString(), to_at: now.toISOString(), limit: String(limit) });
		const scope = get(adminInventoryScope);
		for (const [key, value] of Object.entries({ domain_id: scope.domainId, project_id: scope.projectId, user_id: user, username, service, page: pageFilter, resource_type: resource, resource_id: resourceId, action, status, source, request_id: requestId, interaction_id: interactionId })) {
			if (value.trim()) params.set(key, value.trim());
		}
		return params.toString();
	}
	function message(error: unknown): string {
		return error instanceof ApiError ? error.message : t('events.connectionFailed');
	}
	function date(value: string): string {
		const timestamp = new Date(value);
		return Number.isNaN(timestamp.getTime()) ? value : eventDate.format(timestamp);
	}
	function detailFields(row: EventRecord): [string, string | number | null | undefined][] {
		return [
			[t('events.time'), date(row.created_at)], [t('events.projectId'), row.project_id], [t('events.user'), row.username],
			[t('events.userId'), row.user_id], [t('events.service'), row.service], [t('events.pagePath'), row.page],
			[t('events.source'), row.source], [t('events.status'), row.status], [t('events.httpStatus'), row.http_status],
			[t('events.resourceType'), row.resource_type], [t('events.resourceName'), row.resource_name], [t('events.resourceId'), row.resource_id],
			[t('events.action'), row.action], [t('events.eventType'), row.event_type], [t('events.requestId'), row.request_id],
			[t('events.externalId'), row.external_id], [t('events.errorType'), row.extra?.error_type], [t('events.errorCode'), row.extra?.error_code],
			[t('events.method'), row.extra?.method], [t('events.route'), row.extra?.route], [t('events.stage'), row.extra?.stage],
			[tLogin('method'), row.extra?.auth_method === 'password' ? tLogin('password') : row.extra?.auth_method === 'federated' ? tLogin('federated') : null],
			[t('events.duration'), row.extra?.duration_ms], [t('events.control'), row.extra?.control], [t('events.ordinal'), row.extra?.ordinal],
			[t('events.destination'), row.extra?.destination], [t('events.interactionId'), row.extra?.interaction_id],
			[t('events.severity'), row.extra?.severity], [t('events.logger'), row.extra?.logger],
			[t('events.function'), row.extra?.function], [t('events.line'), row.extra?.line],
		];
	}

	async function loadNext(requestGeneration: number, filters: string, token: string, projectId: string | undefined, next?: number) {
		const owns = () => requestGeneration === generation && $auth.token === token && ($auth.projectId ?? undefined) === projectId;
		if (next) moreLoading = true;
		else loading = true;
		listError = null;
		try {
			const params = new URLSearchParams(filters);
			if (next) params.set('before_id', String(next));
			const rows = await api.get<EventRecord[]>(`${base}?${params}`, token, projectId);
			if (!owns()) return;
			events = next ? [...events, ...rows] : rows;
			cursor = rows.length === limit ? rows[rows.length - 1].id : null;
		} catch (error) {
			if (owns()) listError = message(error);
		} finally {
			if (owns()) { loading = false; moreLoading = false; }
		}
	}

	async function loadStats(requestGeneration: number, filters: string, token: string, projectId: string | undefined) {
		const owns = () => requestGeneration === generation && $auth.token === token && ($auth.projectId ?? undefined) === projectId;
		statsLoading = true;
		statsError = null;
		const params = new URLSearchParams(filters);
		params.delete('limit');
		try {
			const result = await api.get<EventStats>(`${base}/stats?${params}`, token, projectId);
			if (owns()) stats = result;
		} catch (error) {
			if (owns()) statsError = message(error);
		} finally {
			if (owns()) statsLoading = false;
		}
	}

	function reload(filters = applied) {
		const requestGeneration = ++generation;
		++detailGeneration;
		selected = null;
		timeline = []; timelineError = null; timelineLoading = false;
		detailError = null;
		cursor = null;
		listError = null;
		statsError = null;
		loading = false;
		moreLoading = false;
		statsLoading = false;
		const token = $auth.token;
		if (!token) return;
		const projectId = $auth.projectId ?? undefined;
		void loadNext(requestGeneration, filters, token, projectId);
		void loadStats(requestGeneration, filters, token, projectId);
	}

	function refresh() {
		const params = new URLSearchParams(applied);
		const duration = Date.parse(params.get('to_at')!) - Date.parse(params.get('from_at')!);
		const now = Date.now();
		params.set('from_at', new Date(now - duration).toISOString());
		params.set('to_at', new Date(now).toISOString());
		applied = params.toString();
		reload(applied);
	}

	function apply(event: SubmitEvent) {
		event.preventDefault();
		applied = query();
		reload(applied);
	}
	function reset() {
		range = '7d'; service = ''; user = ''; username = ''; pageFilter = ''; resource = ''; resourceId = ''; action = ''; status = ''; source = ''; requestId = ''; interactionId = '';
		observationView0.search = '';
		observationView0.view.reset();
		setAdminInventoryScope('', '');
		applied = query();
		reload(applied);
	}
	function loadMore() {
		if (!cursor || loading || moreLoading || listError) return;
		const token = $auth.token;
		if (token) void loadNext(generation, applied, token, $auth.projectId ?? undefined, cursor);
	}
	function retryList() {
		if (cursor !== null && events.length) {
			listError = null;
			loadMore();
		} else reload();
	}
	function closeDetail() {
		++detailGeneration;
		selected = null;
		detailError = null;
		timeline = []; timelineError = null; timelineLoading = false;
	}
	async function showDetail(row: EventRecord) {
		const changedSelection = selected?.id !== row.id;
		const current = ++detailGeneration;
		selected = row;
		detailLoading = true;
		detailError = null;
		timeline = []; timelineError = null; timelineLoading = false;
		if (changedSelection) {
			timelineView.search = '';
			timelineView.view.reset();
		}
		const token = $auth.token;
		const projectId = $auth.projectId ?? undefined;
		const owns = () => current === detailGeneration && $auth.token === token && ($auth.projectId ?? undefined) === projectId;
		if (!token) { detailLoading = false; return; }
		try {
			const scopeParams = new URLSearchParams();
			const filters = new URLSearchParams(applied);
			for (const name of ['domain_id', 'project_id']) { const value = filters.get(name); if (value) scopeParams.set(name, value); }
			const full = await api.get<EventRecord>(`${base}/${row.id}${scopeParams.size ? `?${scopeParams}` : ''}`, token, projectId);
			if (!owns()) return;
			selected = full;
			detailLoading = false;
			if (full.request_id || full.extra?.interaction_id) {
				timelineLoading = true;
				const params = new URLSearchParams(applied);
				// Preserve authority/domain/project/time bounds, not unrelated list filters.
				for (const name of ['user_id', 'username', 'service', 'page', 'resource_type', 'resource_id', 'action', 'status', 'source', 'request_id', 'interaction_id']) params.delete(name);
				params.set('limit', '50');
				if (full.extra?.interaction_id) params.set('interaction_id', full.extra.interaction_id);
				else if (full.request_id) params.set('request_id', full.request_id);
				try {
					const rows = await api.get<EventRecord[]>(`${base}?${params}`, token, projectId);
					if (owns()) timeline = rows.slice(0, 50).sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id - b.id);
				} catch (error) {
					if (owns()) timelineError = message(error);
				} finally {
					if (owns()) timelineLoading = false;
				}
			}
		} catch (error) {
			if (owns()) detailError = message(error);
		} finally {
			if (owns()) detailLoading = false;
		}
	}

	$effect(() => {
		// The global event feed must never display data from an earlier login or project context.
		void authorityRevision;
		untrack(() => {
			const filters = query();
			applied = filters;
			reload(filters);
		});
	});
	onDestroy(() => { ++generation; ++detailGeneration; for (const unsubscribe of subscriptions) unsubscribe(); });

	// Several header conditions applied together reload the feed once with the final parameters.
	const reloadApplied = coalesceReload(() => reload(applied));
	function eventFilter(param: string, selection: () => string, update: (value: string) => void, options: () => TableOption[], free = true) {
		return nativeObservationFilter(selection, value => {
			update(value);
			// A header condition must not submit unrelated, unapplied form drafts.
			const params = new URLSearchParams(applied);
			if (value.trim()) params.set(param, value.trim());
			else params.delete(param);
			applied = params.toString();
			reloadApplied();
		}, options, free);
	}
	const observationView0 = createObservationView(() => events, () => [
		{ key: 'time', label: t('events.time'), value: row => row.created_at },
		{ key: 'status', label: t('events.status'), value: row => row.status, ...eventFilter('status', () => status, value => { status = value; }, () => ['started', 'success', 'failed', 'observed'].map(value => ({ value, label: t(value === 'started' ? 'events.started' : value === 'success' ? 'events.success' : value === 'failed' ? 'events.failed' : 'events.observed'), count: null })), false) },
		{ key: 'service', label: t('events.service'), value: row => row.service, ...eventFilter('service', () => service, value => { service = value; }, () => observationOptions(events.map(row => row.service))) },
		{ key: 'source', label: t('events.source'), value: row => row.source, ...eventFilter('source', () => source, value => { source = value; }, () => observationOptions(['afterglow', 'openstack', 'browser']), false) },
		{ key: 'page', label: t('events.pagePath'), value: row => row.page, ...eventFilter('page', () => pageFilter, value => { pageFilter = value; }, () => observationOptions(events.map(row => row.page))) },
		{ key: 'project', label: t('events.projectId'), value: row => row.project_id },
		{ key: 'userId', label: t('events.userId'), value: row => row.user_id, ...eventFilter('user_id', () => user, value => { user = value; }, () => observationOptions(events.map(row => row.user_id))) },
		{ key: 'username', label: t('events.username'), value: row => row.username, ...eventFilter('username', () => username, value => { username = value; }, () => observationOptions(events.map(row => row.username))) },
		{ key: 'resource', label: t('events.resourceName'), value: row => row.resource_name },
		{ key: 'resourceType', label: t('events.resourceType'), value: row => row.resource_type, ...eventFilter('resource_type', () => resource, value => { resource = value; }, () => observationOptions(events.map(row => row.resource_type))) },
		{ key: 'resourceId', label: t('events.resourceId'), value: row => row.resource_id, ...eventFilter('resource_id', () => resourceId, value => { resourceId = value; }, () => observationOptions(events.map(row => row.resource_id))) },
		{ key: 'action', label: t('events.action'), value: row => row.action, ...eventFilter('action', () => action, value => { action = value; }, () => observationOptions(events.map(row => row.action))) },
	], row => [row.created_at, row.status, row.service ?? '', row.source, row.project_id, row.username, row.user_id, row.resource_type, row.resource_name ?? '', row.resource_id ?? '', row.action, row.request_id ?? '', row.page ?? '', row.extra?.route ?? '', row.error_message ?? '']);
	function headingDirection(keys: string[]) {
		const sort = observationView0.view.sort;
		return sort && keys.includes(sort.key) ? sort.direction === 'asc' ? 'ascending' : 'descending' : 'none';
	}

</script>

{#snippet eventHeading(keys: string[])}<div class="flex flex-wrap gap-x-3 gap-y-1">{#each keys as key}<TableColumnControl view={observationView0.view} columnKey={key} />{/each}</div>{/snippet}

<PageShell>
	<PageHeader breadcrumb={t('events.breadcrumb')} title={t('events.title')}>
		{#snippet actions()}
			<Button variant="secondary" onclick={refresh} disabled={loading || moreLoading}>{t('events.refresh')}</Button>
		{/snippet}
	</PageHeader>
	<p class="mb-6 text-sm text-ink-2">{t('events.collectionNotice')}</p>
	<p class="mb-6 text-sm tabular-nums text-ink-2" role="status">{t('events.localDelivery', { queued: $interactionAuditHealth.queued, sent: $interactionAuditHealth.sent, dropped: $interactionAuditHealth.dropped, failed: $interactionAuditHealth.failedBatches })}</p>
	{#if $siteConfig.experience_enabled === true}<ExperienceReplayPanel />{/if}

	<Card surface="base" class="mb-6">
		<p class="mb-3 text-xs text-ink-2">{common('table.nativeQueryHelp')}</p>
	<form onsubmit={apply} aria-label={t('events.filters')}>
			<div class="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
				<Field label={t('events.period')} for="event-range">
					<SelectInput id="event-range" bind:value={range}><option value="1d">{t('events.lastDay')}</option><option value="7d">{t('events.lastWeek')}</option><option value="30d">{t('events.lastMonth')}</option></SelectInput>
				</Field>
				<Field label={t('events.requestId')} for="event-request"><TextInput id="event-request" bind:value={requestId} /></Field>
				<Field label={t('events.interactionId')} for="event-interaction"><TextInput id="event-interaction" bind:value={interactionId} /></Field>
			</div>
			<div class="mt-4 flex flex-wrap gap-2"><Button type="submit">{t('events.applyFilters')}</Button><Button type="button" variant="secondary" onclick={reset}>{t('events.reset')}</Button></div>
		</form>
	</Card>

	<section aria-label={t('events.failureAnalysis')} class="mb-6">
		<h2 class="mb-3 text-base font-semibold text-ink-0">{t('events.failureAnalysis')}</h2>
		{#if statsError}<Alert tone="danger" title={t('events.statsFailed')}>{statsError}</Alert>{/if}
		{#if stats && !statsLoading && !statsError}<p class="mb-3 text-sm tabular-nums text-ink-2">{t('events.statsSummary', { total: stats.total, failed: stats.failed, success: stats.success, started: stats.started })}</p>{/if}
		{#if stats && !statsLoading && !statsError}<p class="mb-3 text-sm tabular-nums text-ink-2">{t('events.observedSummary', { count: stats.observed ?? 0 })}</p>{/if}
		{#if statsLoading}<LoadingState variant="section" label={t('events.statsLoading')} />
		{:else if !statsError}
			<div class="motion-stagger grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
				{#each dimensions as dimension}
					<Card surface="base">
						<h3 class="mb-3 text-sm font-semibold text-ink-0">{t(dimension.labelKey)}</h3>
						{#if !stats || stats[dimension.key].every((item) => item.failed === 0)}<p class="text-sm text-ink-2">{t('events.noFailures')}</p>
						{:else}<ol class="space-y-2">
							{#each stats[dimension.key].filter((item) => item.failed > 0) as item (item.key)}
								<li class="flex min-w-0 justify-between gap-3 text-sm"><span class="min-w-0 break-all text-ink-1">{item.key || t('events.unknown')}</span><span class="shrink-0 tabular-nums text-state-danger-text">{t('events.count', { count: item.failed })}</span></li>
							{/each}
						</ol>{/if}
					</Card>
				{/each}
			</div>
		{/if}
	</section>

	<section aria-label={t('events.list')}>
		<h2 class="mb-3 text-base font-semibold text-ink-0">{t('events.list')}</h2>
		{#if loading && events.length}<LoadingState variant="inline" label={t('events.listLoading')} />{/if}
		{#snippet listState(filtered: boolean)}
			{#if listError}
				<Alert tone="danger" title={t('events.listFailed')}>{listError} <Button variant="secondary" size="sm" onclick={retryList}>{t('events.retry')}</Button></Alert>
			{:else if loading && events.length === 0}
				<LoadingState variant="surface" label={t('events.listLoading')} />
			{:else if events.length === 0}
				<Card surface="base"><p class="text-sm text-ink-2">{t('events.noEvents')}</p></Card>
			{:else if filtered}
				<p class="text-sm text-ink-2" role="status">{common('table.noMatches')}</p>
			{/if}
		{/snippet}
		<ObservationTable model={observationView0} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
				{#snippet cards()}
					{@render listState(tableView.rows.length === 0)}
					{#each tableView.rows as row (row.id)}
						<CompactResourceCard>
							<div class="flex min-w-0 items-start justify-between gap-2">
								<span class="min-w-0 font-medium">{row.resource_name || row.resource_type}</span>
							<Pill tone={row.status === 'failed' ? 'danger' : row.status === 'success' ? 'success' : row.status === 'started' ? 'info' : 'neutral'}>{row.status === 'failed' ? t('events.failed') : row.status === 'success' ? t('events.success') : row.status === 'started' ? t('events.started') : row.status === 'observed' ? t('events.observed') : row.status}</Pill>
							</div>
							<dl>
								<div><dt>{t('events.action')}</dt><dd>{row.action}</dd></div>
								<div><dt>{t('events.service')}</dt><dd>{row.service || t('events.unknown')}</dd></div>
								<div><dt>{t('events.time')}</dt><dd>{date(row.created_at)}</dd></div>
							</dl>
							{#snippet details()}
								<dl>
									<div><dt>{t('events.projectId')}</dt><dd class="font-mono">{row.project_id || t('events.unknown')}</dd></div>
									<div><dt>{t('events.user')}</dt><dd>{row.username || row.user_id || t('events.unknown')}</dd></div>
									<div><dt>{t('events.source')}</dt><dd>{row.source}</dd></div>
									<div><dt>{t('events.resourceType')}</dt><dd>{row.resource_type}</dd></div>
								</dl>
							{/snippet}
							{#snippet actions()}
								<Button variant="secondary" size="sm" onclick={() => showDetail(row)} ariaLabel={t('events.viewDetailsAria', { action: row.action, id: row.id })}>{t('events.viewDetails')}</Button>
							{/snippet}
						</CompactResourceCard>
					{/each}
				{/snippet}
			<TableShell>
				<table><thead><tr><TableColumnHeader view={tableView} columnKey="time" /><TableColumnHeader view={tableView} columnKey="status" /><th scope="col" aria-sort={headingDirection(['service', 'source', 'page'])}>{@render eventHeading(['service', 'source', 'page'])}</th><th scope="col" aria-sort={headingDirection(['project', 'username', 'userId'])}>{@render eventHeading(['project', 'username', 'userId'])}</th><th scope="col" aria-sort={headingDirection(['resource', 'resourceType', 'resourceId'])}>{@render eventHeading(['resource', 'resourceType', 'resourceId'])}</th><TableColumnHeader view={tableView} columnKey="action" /><th scope="col">{t('events.details')}</th></tr></thead>
					<tbody>
						{#if listError || tableView.rows.length === 0}
							<TablePlaceholderRow colspan={7}>{@render listState(tableView.rows.length === 0)}</TablePlaceholderRow>
						{/if}
						{#each tableView.rows as row (row.id)}
						<tr in:rowEnter out:rowExit use:rowChanged={row}><td class="whitespace-nowrap tabular-nums">{date(row.created_at)}</td><td><Pill tone={row.status === 'failed' ? 'danger' : row.status === 'success' ? 'success' : row.status === 'started' ? 'info' : 'neutral'}>{row.status === 'failed' ? t('events.failed') : row.status === 'success' ? t('events.success') : row.status === 'started' ? t('events.started') : row.status === 'observed' ? t('events.observed') : row.status}</Pill></td>
						<td>{row.service || t('events.unknown')} <span class="text-ink-2">/ {row.source}</span>{#if row.page}<span class="block max-w-40 truncate text-xs text-ink-2" title={row.page}>{row.page}</span>{/if}</td><td><span class="block max-w-40 truncate" title={row.project_id}>{row.project_id || t('events.unknown')}</span><span class="block max-w-40 truncate text-ink-2" title={row.username || row.user_id}>{row.username || row.user_id || t('events.unknown')}</span></td>
						<td><span class="block max-w-40 truncate" title={row.resource_name || row.resource_type}>{row.resource_name || row.resource_type}</span><span class="block text-ink-2">{row.resource_type}</span></td><td>{row.action}</td><td><Button variant="secondary" size="sm" onclick={() => showDetail(row)} ariaLabel={t('events.viewDetailsAria', { action: row.action, id: row.id })}>{t('events.viewDetails')}</Button></td></tr>
					{/each}</tbody></table>
			</TableShell>
			</ResponsiveTable>
{/snippet}
</ObservationTable>
			{#if cursor}<div class="mt-4 flex justify-center"><Button variant="secondary" disabled={moreLoading || !!listError} ariaBusy={moreLoading} onclick={loadMore}>{#if moreLoading}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{moreLoading ? t('events.loading') : t('events.showMore')}</Button></div>{/if}
	</section>

	{#if selected}
		<SlidePanel onClose={closeDetail} ariaLabel={t('events.detailAria', { id: selected.id })} width="w-full md:w-[60vw] max-w-3xl" resizable={false}>
			<div class="p-4 md:p-6">
				<h2 class="mb-4 text-base font-semibold">{t('events.detailTitle', { id: selected.id })}</h2>
				{#if detailLoading}<LoadingState variant="section" label={t('events.detailLoading')} />{/if}
				{#if detailError}<Alert tone="danger" title={t('events.detailFailed')}>{detailError} <Button variant="secondary" size="sm" onclick={() => selected && showDetail(selected)}>{t('events.retry')}</Button></Alert>{/if}
				{#if !detailLoading && !detailError}
					<dl class="motion-fade grid grid-cols-1 gap-x-6 gap-y-3 text-sm md:grid-cols-2">
						{#each detailFields(selected) as field}
							<div class="min-w-0"><dt class="text-ink-2">{field[0]}</dt><dd class="mt-1 break-all font-mono text-ink-0">{field[1] ?? '—'}</dd></div>
						{/each}
					</dl>
					<h3 class="mt-5 mb-2 text-sm font-semibold">{t('events.errorMessage')}</h3><p class="whitespace-pre-wrap break-words rounded-md border border-line bg-surface-sunken p-3 text-sm text-ink-1">{selected.error_message || (selected.source === 'openstack' ? t('events.openstackErrorNotice') : t('events.noErrorMessage'))}</p>
					<section class="mt-6">
						<h3 class="mb-2 text-sm font-semibold">{t('events.timeline')}</h3>
						<p class="mb-3 text-sm text-ink-2">{t('events.timelineNotice')}</p>
						{#if timelineLoading}<LoadingState variant="section" label={t('events.detailLoading')} />{/if}
						{#if timelineError}<Alert tone="danger" title={t('events.timelineFailed')}>{timelineError} <Button variant="secondary" size="sm" onclick={() => selected && showDetail(selected)}>{t('events.retry')}</Button></Alert>{/if}
						{#if !timelineLoading && !timelineError}
							<RegexSearch id="timeline-search" bind:value={timelineView.search} />
							<TableViewControls view={timelineView.view} class="" />
							<p class="text-xs text-ink-2">{common('table.loadedScope')}</p>
							{#if !visibleTimeline.length}<p class="mt-3 text-sm text-ink-2">{t('events.noTimeline')}</p>
							{:else}<div class="mt-3 max-h-96 overflow-auto rounded-md border border-line p-3" role="region" aria-label={t('events.timeline')}>
								<ol class="space-y-4">
									{#each visibleTimeline as item (item.id)}
										<li class="min-w-0 text-sm">
											<p class="break-words font-medium">{item.source === 'browser' ? t('events.browser') : item.source} · {item.action} · {item.status === 'observed' ? t('events.observed') : item.status === 'started' ? t('events.started') : item.status === 'success' ? t('events.success') : item.status === 'failed' ? t('events.failed') : item.status}</p>
											<p class="mt-1 break-all text-ink-2">{date(item.created_at)} · {item.extra?.method ?? '—'} {item.extra?.route ?? item.page ?? '—'} · {item.extra?.stage ?? '—'}</p>
											{#if item.extra?.control}<p class="mt-1 break-all text-ink-2">{t('events.control')}: {item.extra.control} · {t('events.ordinal')}: {item.extra.ordinal ?? '—'} · {t('events.destination')}: {item.extra.destination ?? '—'}</p>{/if}
											{#if item.http_status != null || item.extra?.duration_ms != null}<p class="mt-1 tabular-nums text-ink-2">{t('events.httpStatus')}: {item.http_status ?? '—'} · {t('events.duration')}: {item.extra?.duration_ms ?? '—'}</p>{/if}
											{#if item.extra?.severity}<p class="mt-1 break-all text-ink-2">{t('events.severity')}: {item.extra.severity} · {item.extra.logger ?? '—'} · {item.extra.function ?? '—'}:{item.extra.line ?? '—'}</p>{/if}
											<Button variant="secondary" size="sm" onclick={() => showDetail(item)} ariaLabel={t('events.viewDetailsAria', { action: item.action, id: item.id })}>{t('events.viewDetails')}</Button>
										</li>
									{/each}
								</ol>
							</div>{/if}
						{/if}
					</section>
				{/if}
			</div>
		</SlidePanel>
	{/if}
</PageShell>
