<script lang="ts">
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createObservationView, nativeObservationFilter, type ObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { onMount } from 'svelte';
	import { Alert, Button, Card, Field, PageHeader, PageShell, SelectInput, TableShell, TextInput } from '$lib/components/ui';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { adminTelemetryRequest, TelemetryError } from '$lib/api/adminTelemetry';
	import type {
		GnocchiOverview, MetricMeasures, NativeMetric, NativePage, NativeResource, NativeSection, TelemetryStatus,
	} from '$lib/api/adminTelemetry';
	import { t } from '$lib/i18n/ns/admin-telemetry';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import NativeStatus from './NativeStatus.svelte';
	import { createTelemetryContext, type TelemetryContext } from './context';

	let context: TelemetryContext | undefined;
	let allowed = $state(false);
	let overview = $state<GnocchiOverview | null>(null);
	let overviewLoading = $state(false);
	let overviewFailure = $state<TelemetryStatus | null>(null);
	let resources = $state<NativePage<NativeResource> | null>(null);
	let resourcesLoading = $state(false);
	let metrics = $state<NativePage<NativeMetric> | null>(null);
	let metricsLoading = $state(false);
	let resourceType = $state('generic');
	let resourceMarkers = $state<(string | null)[]>([null]);
	let metricMarkers = $state<(string | null)[]>([null]);
	let selectedResource = $state<NativeResource | null>(null);
	let selectedMetric = $state<NativeMetric | null>(null);
	let measures = $state<MetricMeasures | null>(null);
	let measuresLoading = $state(false);
	let hours = $state('1');
	let aggregation = $state('mean');
	let granularity = $state('');
	let overviewGeneration = 0;
	let resourceGeneration = 0;
	let metricGeneration = 0;
	let measuresGeneration = 0;
	let contextGeneration = 0;
	const standardAggregations = ['mean', 'min', 'max', 'sum', 'std', 'count', 'median', 'first', 'last', '95pct'];
	const types = $derived([...new Set(['generic', ...(overview?.resource_types.data ?? []).map(item => typeof item === 'string' ? item : item.name)])]);
	const aggregations = $derived([...new Set([...standardAggregations,
		...(overview?.archive_policies.data ?? []).flatMap(policy => policy.aggregation_methods ?? [])])]);
	const validRange = $derived(Number.isInteger(Number(hours)) && Number(hours) >= 1 && Number(hours) <= 168
		&& (granularity.trim() === '' || (Number.isFinite(Number(granularity)) && Number(granularity) > 0)));

	function failure(error: unknown): TelemetryStatus {
		if (error instanceof TelemetryError) {
			if (error.status === 403) return 'forbidden';
			if (error.status === 404) return 'not_found';
			if (error.code === 'telemetry_not_configured') return 'not_configured';
		}
		return 'unavailable';
	}
	function pageFailure<T>(error: unknown): NativePage<T> {
		return { status: failure(error), error: 'telemetry_read_failed', items: [], next_marker: null, truncated: false };
	}
	function scrollTable(event: KeyboardEvent) {
		if (event.target !== event.currentTarget || event.altKey || event.ctrlKey || event.metaKey) return;
		const viewport = (event.currentTarget as HTMLElement).firstElementChild as HTMLElement | null;
		if (!viewport || viewport.scrollWidth <= viewport.clientWidth) return;
		if (event.key === 'ArrowLeft') viewport.scrollLeft -= 80;
		else if (event.key === 'ArrowRight') viewport.scrollLeft += 80;
		else if (event.key === 'Home') viewport.scrollLeft = 0;
		else if (event.key === 'End') viewport.scrollLeft = viewport.scrollWidth - viewport.clientWidth;
		else return;
		event.preventDefault();
	}
	function raw(value: unknown): string {
		if (value === null || value === undefined) return t('gnocchi.notReported');
		if (typeof value === 'object') return JSON.stringify(value);
		return String(value);
	}
	function policyName(metric: NativeMetric): string {
		const policy = metric.archive_policy;
		return raw(metric.archive_policy_name ?? (policy && typeof policy === 'object' && 'name' in policy ? policy.name : null));
	}
	function diagnosticRows(value: unknown, path = ''): { path: string; value: unknown }[] {
		if (value !== null && typeof value === 'object') {
			return Object.entries(value).flatMap(([key, child]) => diagnosticRows(child, path ? `${path}.${key}` : key));
		}
		return [{ path, value }];
	}
	function clearMeasures() {
		++measuresGeneration;
		measures = null;
		measuresLoading = false;
	}
	function clearMetric() { clearMeasures(); selectedMetric = null; }
	function reset() {
		++overviewGeneration; ++resourceGeneration; ++metricGeneration;
		overview = null; overviewFailure = null; overviewLoading = false;
		resources = null; resourcesLoading = false; metrics = null; metricsLoading = false;
		resourceMarkers = [null]; metricMarkers = [null]; resourceType = 'generic';
		selectedResource = null; clearMetric();
		hours = '1'; aggregation = 'mean'; granularity = '';
		for (const model of [observationView1, observationView2, observationView3, observationView4, observationView5, capabilitiesView, processingView]) {
			model.search = '';
			model.view.reset();
		}
	}
	async function loadOverview() {
		const ticket = context?.capture();
		if (!ticket) return;
		const generation = ++overviewGeneration;
		overviewFailure = null; overviewLoading = true;
		try {
			const result = await adminTelemetryRequest<GnocchiOverview>('/gnocchi', ticket.authority);
			if (ticket.current() && generation === overviewGeneration) overview = result;
		} catch (error) {
			if (ticket.current() && generation === overviewGeneration) overviewFailure = failure(error);
		} finally {
			if (ticket.current() && generation === overviewGeneration) overviewLoading = false;
		}
	}
	async function loadResources() {
		const ticket = context?.capture();
		if (!ticket) return;
		const generation = ++resourceGeneration;
		const type = resourceType;
		const marker = resourceMarkers.at(-1);
		resources = null; resourcesLoading = true; selectedResource = null;
		const params = new URLSearchParams({ type, limit: '25' });
		if (marker) params.set('marker', marker);
		const current = () => ticket.current() && generation === resourceGeneration && type === resourceType && marker === resourceMarkers.at(-1);
		try {
			const result = await adminTelemetryRequest<NativePage<NativeResource>>(`/gnocchi/resources?${params}`, ticket.authority);
			if (current()) resources = result;
		} catch (error) { if (current()) resources = pageFailure(error); }
		finally { if (current()) resourcesLoading = false; }
	}
	async function loadMetrics() {
		const ticket = context?.capture();
		if (!ticket) return;
		const generation = ++metricGeneration;
		const marker = metricMarkers.at(-1);
		metrics = null; metricsLoading = true;
		const params = new URLSearchParams({ limit: '25' });
		if (marker) params.set('marker', marker);
		const current = () => ticket.current() && generation === metricGeneration && marker === metricMarkers.at(-1);
		try {
			const result = await adminTelemetryRequest<NativePage<NativeMetric>>(`/gnocchi/metrics?${params}`, ticket.authority);
			if (current()) metrics = result;
		} catch (error) { if (current()) metrics = pageFailure(error); }
		finally { if (current()) metricsLoading = false; }
	}
	function refresh() {
		selectedResource = null; clearMetric();
		void loadOverview(); void loadResources(); void loadMetrics();
	}
	function pageResources(direction: 'next' | 'previous') {
		if (direction === 'next') {
			if (!resources?.next_marker) return;
			resourceMarkers = [...resourceMarkers, resources.next_marker];
		} else resourceMarkers = resourceMarkers.slice(0, -1);
		clearMetric(); void loadResources();
	}
	function pageMetrics(direction: 'next' | 'previous') {
		if (direction === 'next') {
			if (!metrics?.next_marker) return;
			metricMarkers = [...metricMarkers, metrics.next_marker];
		} else metricMarkers = metricMarkers.slice(0, -1);
		clearMetric(); void loadMetrics();
	}
	function selectResource(resource: NativeResource) { selectedResource = resource; clearMetric(); }
	function selectMetric(metric: NativeMetric) { clearMeasures(); selectedMetric = metric; void loadMeasures(); }
	async function loadMeasures() {
		const ticket = context?.capture();
		if (!ticket || !selectedMetric || !validRange) return;
		const generation = ++measuresGeneration;
		const id = selectedMetric.id;
		const range = `${hours}/${aggregation}/${granularity}`;
		measures = null; measuresLoading = true;
		const params = new URLSearchParams({ hours: String(Number(hours)), aggregation });
		if (granularity.trim()) params.set('granularity', String(Number(granularity)));
		const current = () => ticket.current() && generation === measuresGeneration && id === selectedMetric?.id && range === `${hours}/${aggregation}/${granularity}`;
		try {
			const result = await adminTelemetryRequest<MetricMeasures>(`/gnocchi/metrics/${encodeURIComponent(id)}/measures?${params}`, ticket.authority);
			if (current()) measures = result;
		} catch (error) {
			if (current()) measures = { status: failure(error), error: 'telemetry_read_failed', metric: null, measures: [], truncated: false };
		} finally { if (current()) measuresLoading = false; }
	}
	onMount(() => {
		context = createTelemetryContext(() => {
			const generation = ++contextGeneration;
			reset(); allowed = context?.allowed() ?? false;
			queueMicrotask(() => {
				if (generation !== contextGeneration || !context?.allowed()) return;
				allowed = true; refresh();
			});
		});
		allowed = context.allowed();
		if (allowed) refresh();
		return () => { ++contextGeneration; reset(); context?.dispose(); };
	});

	const observationView1 = createObservationView(() => (overview?.archive_policies.data ?? []), () => ([{ key: 'name', label: t('name'), value: row => row.name }, { key: 'window', label: t('gnocchi.backWindow'), value: row => row.back_window }, { key: 'methods', label: t('gnocchi.aggregationMethods'), value: row => row.aggregation_methods?.join(', ') }, { key: 'definition', label: t('gnocchi.definition'), value: row => row.definition?.map(tier => `${tier.granularity} / ${tier.points} / ${tier.timespan}`).join(', ') }]));
	const observationView2 = createObservationView(() => (overview?.archive_policy_rules.data ?? []), () => ([{ key: 'name', label: t('name'), value: row => row.name }, { key: 'pattern', label: t('gnocchi.pattern'), value: row => row.metric_pattern }, { key: 'policy', label: t('gnocchi.archivePolicy'), value: row => row.archive_policy_name }]));
	const observationView3 = createObservationView(() => (resources?.items ?? []), () => ([{ key: 'id', label: t('gnocchi.id'), value: row => row.id }, { key: 'type', label: t('type'), value: row => row.type, ...nativeObservationFilter(() => resourceType === 'generic' ? '' : resourceType, value => { resourceType = value || 'generic'; resourceMarkers = [null]; selectedResource = null; clearMetric(); void loadResources(); }, () => types.map(value => ({ value, label: value, count: null })), false) }, { key: 'project', label: t('gnocchi.project'), value: row => row.project_id }, { key: 'started', label: t('gnocchi.started'), value: row => row.started_at }, { key: 'ended', label: t('gnocchi.ended'), value: row => row.ended_at }]));
	const observationView4 = createObservationView(() => (metrics?.items ?? []), () => ([{ key: 'id', label: t('gnocchi.id'), value: row => row.id }, { key: 'name', label: t('name'), value: row => row.name }, { key: 'unit', label: t('unit'), value: row => row.unit }, { key: 'resource', label: t('gnocchi.resourceId'), value: row => row.resource_id }, { key: 'policy', label: t('gnocchi.archivePolicy'), value: row => policyName(row) }]));
	const observationView5 = createObservationView(() => (measures?.measures ?? []), () => ([{ key: 'time', label: t('gnocchi.timestamp'), value: row => row.timestamp }, { key: 'grain', label: t('gnocchi.nativeGrain'), value: row => row.granularity }, { key: 'value', label: t('gnocchi.value'), value: row => row.value }, { key: 'unit', label: t('unit'), value: row => measures?.metric?.unit ?? selectedMetric?.unit }]));
	const capabilitiesView = createObservationView(() => overview?.capabilities.data == null ? [] : diagnosticRows(overview.capabilities.data), () => [{ key: 'field', label: t('gnocchi.field'), value: row => row.path }, { key: 'value', label: t('gnocchi.value'), value: row => typeof row.value === 'string' || typeof row.value === 'number' || typeof row.value === 'boolean' ? row.value : null }]);
	const processingView = createObservationView(() => overview?.processing.data == null ? [] : diagnosticRows(overview.processing.data), () => [{ key: 'field', label: t('gnocchi.field'), value: row => row.path }, { key: 'value', label: t('gnocchi.value'), value: row => typeof row.value === 'string' || typeof row.value === 'number' || typeof row.value === 'boolean' ? row.value : null }]);
</script>

{#snippet noMatches()}
	<p class="px-4 py-3 text-sm text-ink-2" role="status">{tc('table.noMatches')}</p>
{/snippet}

{#snippet diagnosticPlaceholder(section: NativeSection | undefined, count: number, retry = false, requireAvailable = false)}
	{#if section}
		<NativeStatus status={section.status} error={section.error} />
		{#if count}{@render noMatches()}
		{:else}<p class="px-4 py-3 text-sm text-ink-2">{t(section.data === null || (requireAvailable && section.status !== 'available') ? 'gnocchi.noSectionData' : 'gnocchi.emptySection')}</p>{/if}
	{:else if overviewLoading}
		<LoadingState variant="surface" label={t('loading')} />
	{:else if overviewFailure}
		{#if retry}
			<NativeStatus status={overviewFailure} />
			<Button variant="secondary" onclick={loadOverview}>{t('retry')}</Button>
		{:else}
			<p class="px-4 py-3 text-sm text-ink-2">{t('gnocchi.noSectionData')}</p>
		{/if}
	{/if}
{/snippet}

{#snippet pagePlaceholder(page: NativePage<unknown> | null, loading: boolean)}
	{#if loading && !page?.items.length}
		<LoadingState variant="surface" label={t('loading')} />
	{:else if page}
		<NativeStatus status={page.status} error={page.error} />
		{#if page.items.length}{@render noMatches()}
		{:else}<p class="px-4 py-3 text-sm text-ink-2">{t(page.status === 'available' ? 'gnocchi.emptyPage' : 'gnocchi.unverifiedPage')}</p>{/if}
	{/if}
{/snippet}

{#snippet measuresPlaceholder()}
	{#if measuresLoading && !measures?.measures.length}
		<LoadingState variant="surface" label={t('loading')} />
	{:else if measures}
		<NativeStatus status={measures.status} error={measures.error} />
		{#if measures.measures.length}{@render noMatches()}
		{:else}<p class="px-4 py-3 text-sm text-ink-2">{t(measures.status === 'available' && !measures.truncated ? 'gnocchi.noData' : 'gnocchi.noVerifiedSamples')}</p>{/if}
	{:else}
		<p class="px-4 py-3 text-sm text-ink-2">{t('gnocchi.pendingMeasures')}</p>
	{/if}
{/snippet}

{#snippet nativeDiagnostics(label: string, section: NativeSection | undefined, model: ObservationView<ReturnType<typeof diagnosticRows>[number]>, retry = false)}
	{@const count = model.sourceCount}
	<section aria-label={label} class="space-y-3 min-w-0">
		<h2 class="text-sm font-semibold text-ink-0">{label}</h2>
		{#if section && model.view.rows.length}<NativeStatus status={section.status} error={section.error} />{/if}
		<ObservationTable {model} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
				{#snippet cards()}
					{#if tableView.rows.length}<CompactResourceCard><p class="font-medium">{label}</p><p>{t('gnocchi.field')}: {count.toLocaleString(intlLocale())}</p>{#snippet details()}<dl class="space-y-2">{#each tableView.rows as row}<div><dt class="break-all">{row.path}</dt><dd class="tabular-nums break-all">{raw(row.value)}</dd></div>{/each}</dl>{/snippet}</CompactResourceCard>
					{:else}{@render diagnosticPlaceholder(section, count, retry)}{/if}
				{/snippet}
			<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
			<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
			<div role="region" aria-label={label} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
				<caption class="sr-only">{label}</caption>
				<thead><tr><TableColumnHeader view={tableView} columnKey="field" /><TableColumnHeader view={tableView} columnKey="value" /></tr></thead>
				<tbody>{#each tableView.rows as row}<tr><th scope="row" class="break-all">{row.path}</th><td class="tabular-nums break-all">{raw(row.value)}</td></tr>
				{:else}<TablePlaceholderRow colspan={2}>{@render diagnosticPlaceholder(section, count, retry)}</TablePlaceholderRow>{/each}</tbody>
			</table></TableShell></div>
			</ResponsiveTable>
{/snippet}
</ObservationTable>
	</section>
{/snippet}

<PageShell>
	<PageHeader breadcrumb={t('gnocchi.breadcrumb')} title={t('gnocchi.title')} subtitle={t('gnocchi.subtitle')}>
		{#snippet actions()}
			<Button variant="secondary" disabled={!allowed} onclick={refresh}>{t('refresh')}</Button>
			<Button variant="link" href="/admin/monitoring/aodh">{t('gnocchi.aodh')}</Button>
		{/snippet}
	</PageHeader>
	{#if !allowed}
		<Alert tone="neutral">{t('gnocchi.accessRequired')}</Alert>
	{:else}
		<div class="space-y-6">
			<Alert tone="info">{t('gnocchi.processingHelp')}</Alert>
			{#if overviewLoading && overview}<LoadingState variant="inline" label={t('loading')} />{/if}
			{#if overviewFailure && overview}<NativeStatus status={overviewFailure} /><Button variant="secondary" onclick={loadOverview}>{t('retry')}</Button>{/if}
			{#if overview}
				<NativeStatus status={overview.status} error={overview.error} />
				<p class="text-xs text-ink-2">{t('checkedAt')}: <time datetime={overview.checked_at}>{overview.checked_at}</time></p>
			{/if}
				<div class="grid min-w-0 gap-4 lg:grid-cols-2">
					<Card>{@render nativeDiagnostics(t('gnocchi.capabilities'), overview?.capabilities, capabilitiesView, true)}</Card>
					<Card>{@render nativeDiagnostics(t('gnocchi.processing'), overview?.processing, processingView)}</Card>
				</div>
				<section aria-label={t('gnocchi.archivePolicies')} class="space-y-3">
					<h2 class="text-sm font-semibold text-ink-0">{t('gnocchi.archivePolicies')}</h2>
					{#if overview && observationView1.view.rows.length}<NativeStatus status={overview.archive_policies.status} error={overview.archive_policies.error} />{/if}
					<ObservationTable model={observationView1} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
							{#snippet cards()}{#each tableView.rows as policy}<CompactResourceCard><p class="font-medium">{policy.name}</p><p>{t('gnocchi.backWindow')}: {raw(policy.back_window)}</p><p>{t('gnocchi.aggregationMethods')}: {policy.aggregation_methods?.join(', ') ?? t('gnocchi.notReported')}</p>{#snippet details()}<p>{t('gnocchi.definition')}</p>{#each policy.definition ?? [] as tier}<div class="tabular-nums">{raw(tier.granularity)} / {raw(tier.points)} / {raw(tier.timespan)}</div>{:else}{t('gnocchi.notReported')}{/each}{/snippet}</CompactResourceCard>
							{:else}{@render diagnosticPlaceholder(overview?.archive_policies, observationView1.sourceCount, false, true)}{/each}{/snippet}
						<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
						<div role="region" aria-label={t('gnocchi.archivePolicies')} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
							<caption class="sr-only">{t('gnocchi.archivePolicies')}</caption>
							<thead><tr><TableColumnHeader view={tableView} columnKey="name" /><TableColumnHeader view={tableView} columnKey="window" /><TableColumnHeader view={tableView} columnKey="methods" /><TableColumnHeader view={tableView} columnKey="definition" /></tr></thead>
							<tbody>{#each tableView.rows as policy}<tr><th scope="row">{policy.name}</th><td>{raw(policy.back_window)}</td><td>{policy.aggregation_methods?.join(', ') ?? t('gnocchi.notReported')}</td><td>{#each policy.definition ?? [] as tier}<div class="tabular-nums">{raw(tier.granularity)} / {raw(tier.points)} / {raw(tier.timespan)}</div>{:else}{t('gnocchi.notReported')}{/each}</td></tr>
							{:else}<TablePlaceholderRow colspan={4}>{@render diagnosticPlaceholder(overview?.archive_policies, observationView1.sourceCount, false, true)}</TablePlaceholderRow>{/each}</tbody>
						</table></TableShell></div>
						</ResponsiveTable>
{/snippet}
</ObservationTable>
				</section>
				<section aria-label={t('gnocchi.archivePolicyRules')} class="space-y-3">
					<h2 class="text-sm font-semibold text-ink-0">{t('gnocchi.archivePolicyRules')}</h2>
					{#if overview && observationView2.view.rows.length}<NativeStatus status={overview.archive_policy_rules.status} error={overview.archive_policy_rules.error} />{/if}
					<ObservationTable model={observationView2} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
							{#snippet cards()}{#each tableView.rows as rule}<CompactResourceCard><p class="font-medium">{rule.name}</p><p>{t('gnocchi.pattern')}: {raw(rule.metric_pattern)}</p><p>{t('gnocchi.archivePolicy')}: {raw(rule.archive_policy_name)}</p></CompactResourceCard>
							{:else}{@render diagnosticPlaceholder(overview?.archive_policy_rules, observationView2.sourceCount, false, true)}{/each}{/snippet}
						<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
						<div role="region" aria-label={t('gnocchi.archivePolicyRules')} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
							<caption class="sr-only">{t('gnocchi.archivePolicyRules')}</caption>
							<thead><tr><TableColumnHeader view={tableView} columnKey="name" /><TableColumnHeader view={tableView} columnKey="pattern" /><TableColumnHeader view={tableView} columnKey="policy" /></tr></thead>
							<tbody>{#each tableView.rows as rule}<tr><th scope="row">{rule.name}</th><td>{raw(rule.metric_pattern)}</td><td>{raw(rule.archive_policy_name)}</td></tr>
							{:else}<TablePlaceholderRow colspan={3}>{@render diagnosticPlaceholder(overview?.archive_policy_rules, observationView2.sourceCount, false, true)}</TablePlaceholderRow>{/each}</tbody>
						</table></TableShell></div>
						</ResponsiveTable>
{/snippet}
</ObservationTable>
				</section>
			{#if overview}
				<section aria-label={t('gnocchi.resourceTypes')} class="space-y-3">
					<h2 class="text-sm font-semibold text-ink-0">{t('gnocchi.resourceTypes')}</h2>
					<NativeStatus status={overview.resource_types.status} error={overview.resource_types.error} />
					{#if overview.resource_types.data?.length}<ul class="flex flex-wrap gap-3 text-sm text-ink-1">{#each overview.resource_types.data as type}<li>{typeof type === 'string' ? type : type.name}</li>{/each}</ul>
					{:else}<p class="text-sm text-ink-2">{t(overview.resource_types.status === 'available' && overview.resource_types.data !== null ? 'gnocchi.emptySection' : 'gnocchi.noSectionData')}</p>{/if}
				</section>
			{/if}

			<section aria-label={t('gnocchi.resources')} class="space-y-3">
				<h2 class="text-sm font-semibold text-ink-0">{t('gnocchi.resources')}</h2>
				<p class="text-sm text-ink-2">{t('gnocchi.resourceHelp')}</p>
				<div class="flex flex-wrap items-end gap-3">
					<Button variant="secondary" onclick={() => { clearMetric(); void loadResources(); }}>{t('refresh')}</Button>
				</div>
				{#if resourcesLoading && resources?.items.length}<LoadingState variant="inline" label={t('loading')} />{/if}
				{#if resources}
					{#if observationView3.view.rows.length}<NativeStatus status={resources.status} error={resources.error} />{/if}
					{#if resources.status === 'available' || (resources.status === 'partial' && resources.items.length > 0)}<p class="text-xs text-ink-2">{t('gnocchi.loadedPage', { page: resourceMarkers.length, count: resources.items.length })}</p>{/if}
					{#if resources.truncated}<Alert tone="warning">{t('gnocchi.pageTruncated')}</Alert>{/if}
				{/if}
						<ObservationTable model={observationView3} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
							{#snippet cards()}{#each tableView.rows as resource}<CompactResourceCard selected={selectedResource?.id === resource.id}><Button variant="link" ariaPressed={selectedResource?.id === resource.id} onclick={() => selectResource(resource)}>{resource.id}</Button><p>{t('type')}: {raw(resource.type)}</p>{#snippet details()}<dl class="space-y-2"><div><dt>{t('gnocchi.project')}</dt><dd class="font-mono break-all">{raw(resource.project_id)}</dd></div><div><dt>{t('gnocchi.started')}</dt><dd>{raw(resource.started_at)}</dd></div><div><dt>{t('gnocchi.ended')}</dt><dd>{raw(resource.ended_at)}</dd></div></dl>{/snippet}</CompactResourceCard>
							{:else}{@render pagePlaceholder(resources, resourcesLoading)}{/each}{/snippet}
						<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
						<div role="region" aria-label={t('gnocchi.resources')} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
							<caption class="sr-only">{t('gnocchi.resources')}</caption>
							<thead><tr><TableColumnHeader view={tableView} columnKey="id" /><TableColumnHeader view={tableView} columnKey="type" /><TableColumnHeader view={tableView} columnKey="project" /><TableColumnHeader view={tableView} columnKey="started" /><TableColumnHeader view={tableView} columnKey="ended" /></tr></thead>
							<tbody>{#each tableView.rows as resource}<tr data-selected={selectedResource?.id === resource.id}><td><Button variant="link" ariaPressed={selectedResource?.id === resource.id} onclick={() => selectResource(resource)}>{resource.id}</Button></td><td>{raw(resource.type)}</td><td class="font-mono">{raw(resource.project_id)}</td><td>{raw(resource.started_at)}</td><td>{raw(resource.ended_at)}</td></tr>
							{:else}<TablePlaceholderRow colspan={5}>{@render pagePlaceholder(resources, resourcesLoading)}</TablePlaceholderRow>{/each}</tbody>
						</table></TableShell></div>
						</ResponsiveTable>
{/snippet}
</ObservationTable>
				<div class="flex flex-wrap gap-2" role="group" aria-label={t('gnocchi.resources')}>
					<Button variant="secondary" disabled={resourceMarkers.length <= 1} onclick={() => pageResources('previous')}>{t('previous')}</Button>
					<Button variant="secondary" disabled={resourcesLoading || !resources?.next_marker} onclick={() => pageResources('next')}>{t('next')}</Button>
				</div>
				<p class="text-xs text-ink-2">{t('gnocchi.pagingHelp')}</p>
				<Card><h3 class="mb-3 text-sm font-semibold text-ink-0">{t('gnocchi.resourceMetrics')}</h3>
					{#if selectedResource}<p class="mb-2 break-all font-mono text-xs text-ink-2">{selectedResource.id}</p><div class="flex flex-wrap gap-2">{#each Object.entries(selectedResource.metrics ?? {}) as [name, id]}<Button variant="link" ariaPressed={selectedMetric?.id === id} onclick={() => selectMetric({ id, name, resource_id: selectedResource!.id })}>{name} · {id}</Button>{:else}<p class="text-sm text-ink-2">{t('gnocchi.noResourceMetrics')}</p>{/each}</div>
					{:else}<p class="text-sm text-ink-2">{t('gnocchi.selectResource')}</p>{/if}
				</Card>
			</section>

			<section aria-label={t('gnocchi.metrics')} class="space-y-3">
				<div class="flex flex-wrap items-center gap-3"><h2 class="mr-auto text-sm font-semibold text-ink-0">{t('gnocchi.metrics')}</h2><Button variant="secondary" onclick={() => { clearMetric(); void loadMetrics(); }}>{t('refresh')}</Button></div>
				<p class="text-sm text-ink-2">{t('gnocchi.metricHelp')}</p>
				{#if metricsLoading && metrics?.items.length}<LoadingState variant="inline" label={t('loading')} />{/if}
				{#if metrics}
					{#if observationView4.view.rows.length}<NativeStatus status={metrics.status} error={metrics.error} />{/if}
					{#if metrics.status === 'available' || (metrics.status === 'partial' && metrics.items.length > 0)}<p class="text-xs text-ink-2">{t('gnocchi.loadedPage', { page: metricMarkers.length, count: metrics.items.length })}</p>{/if}
					{#if metrics.truncated}<Alert tone="warning">{t('gnocchi.pageTruncated')}</Alert>{/if}
				{/if}
						<ObservationTable model={observationView4} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
							{#snippet cards()}{#each tableView.rows as metric}<CompactResourceCard selected={selectedMetric?.id === metric.id}><Button variant="link" ariaLabel={metric.name ? `${metric.name} · ${metric.id}` : metric.id} ariaPressed={selectedMetric?.id === metric.id} onclick={() => selectMetric(metric)}>{metric.name || metric.id}</Button><p>{t('unit')}: {metric.unit ?? t('gnocchi.unitUnknown')}</p>{#snippet details()}<dl class="space-y-2"><div><dt>{t('gnocchi.id')}</dt><dd class="font-mono break-all">{metric.id}</dd></div><div><dt>{t('gnocchi.resourceId')}</dt><dd class="font-mono break-all">{raw(metric.resource_id)}</dd></div><div><dt>{t('gnocchi.archivePolicy')}</dt><dd>{policyName(metric)}</dd></div></dl>{/snippet}</CompactResourceCard>
							{:else}{@render pagePlaceholder(metrics, metricsLoading)}{/each}{/snippet}
						<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
						<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
						<div role="region" aria-label={t('gnocchi.metrics')} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
							<caption class="sr-only">{t('gnocchi.metrics')}</caption>
							<thead><tr><TableColumnHeader view={tableView} columnKey="id" /><TableColumnHeader view={tableView} columnKey="name" /><TableColumnHeader view={tableView} columnKey="unit" /><TableColumnHeader view={tableView} columnKey="resource" /><TableColumnHeader view={tableView} columnKey="policy" /></tr></thead>
							<tbody>{#each tableView.rows as metric}<tr data-selected={selectedMetric?.id === metric.id}><td><Button variant="link" ariaPressed={selectedMetric?.id === metric.id} onclick={() => selectMetric(metric)}>{metric.id}</Button></td><td>{raw(metric.name)}</td><td>{metric.unit ?? t('gnocchi.unitUnknown')}</td><td class="font-mono">{raw(metric.resource_id)}</td><td>{policyName(metric)}</td></tr>
							{:else}<TablePlaceholderRow colspan={5}>{@render pagePlaceholder(metrics, metricsLoading)}</TablePlaceholderRow>{/each}</tbody>
						</table></TableShell></div>
						</ResponsiveTable>
{/snippet}
</ObservationTable>
				<div class="flex flex-wrap gap-2" role="group" aria-label={t('gnocchi.metrics')}>
					<Button variant="secondary" disabled={metricMarkers.length <= 1} onclick={() => pageMetrics('previous')}>{t('previous')}</Button>
					<Button variant="secondary" disabled={metricsLoading || !metrics?.next_marker} onclick={() => pageMetrics('next')}>{t('next')}</Button>
				</div>
				<p class="text-xs text-ink-2">{t('gnocchi.pagingHelp')}</p>
			</section>

			<section aria-label={t('gnocchi.measures')} class="space-y-3">
				<h2 class="text-sm font-semibold text-ink-0">{t('gnocchi.measures')}</h2>
				<p class="text-sm text-ink-2">{t('gnocchi.measuresHelp')}</p>
				{#if selectedMetric}
					<p class="break-all text-sm text-ink-1">{selectedMetric.name ?? t('gnocchi.notReported')} · <span class="font-mono">{selectedMetric.id}</span></p>
					<div class="grid gap-3 md:grid-cols-3">
						<Field for="gnocchi-hours" label={t('gnocchi.hours')}><TextInput id="gnocchi-hours" value={hours} inputmode="numeric" ariaInvalid={!validRange} oninput={event => { hours = (event.currentTarget as HTMLInputElement).value; clearMeasures(); }} /></Field>
						<Field for="gnocchi-aggregation" label={t('gnocchi.aggregation')}><SelectInput id="gnocchi-aggregation" value={aggregation} onchange={event => { aggregation = (event.currentTarget as HTMLSelectElement).value; clearMeasures(); }}>{#each aggregations as method}<option value={method}>{method}</option>{/each}</SelectInput></Field>
						<Field for="gnocchi-granularity" label={t('gnocchi.granularity')} help={t('gnocchi.granularityHelp')}><TextInput id="gnocchi-granularity" value={granularity} inputmode="decimal" ariaInvalid={!validRange} oninput={event => { granularity = (event.currentTarget as HTMLInputElement).value; clearMeasures(); }} /></Field>
					</div>
					{#if !validRange}<Alert tone="warning">{t('gnocchi.invalidRange')}</Alert>{/if}
					<Button variant="secondary" disabled={!validRange || measuresLoading} onclick={loadMeasures}>{t('gnocchi.readMeasures')}</Button>
					{#if measuresLoading && measures?.measures.length}<LoadingState variant="inline" label={t('loading')} />{/if}
					{#if measures}
						{#if observationView5.view.rows.length}<NativeStatus status={measures.status} error={measures.error} />{/if}
						<p class="text-sm text-ink-1">{t('unit')}: {measures.metric?.unit ?? selectedMetric.unit ?? t('gnocchi.unitUnknown')}</p>
						{#if measures.metric}
							<dl class="grid gap-2 text-sm text-ink-1 md:grid-cols-2">
								<div><dt class="text-xs text-ink-2">{t('name')}</dt><dd class="break-all">{raw(measures.metric.name)}</dd></div>
								<div><dt class="text-xs text-ink-2">{t('gnocchi.id')}</dt><dd class="break-all font-mono">{measures.metric.id}</dd></div>
								<div><dt class="text-xs text-ink-2">{t('gnocchi.resourceId')}</dt><dd class="break-all font-mono">{raw(measures.metric.resource_id)}</dd></div>
								<div><dt class="text-xs text-ink-2">{t('gnocchi.archivePolicy')}</dt><dd class="break-all">{raw(measures.metric.archive_policy_name ?? measures.metric.archive_policy)}</dd></div>
							</dl>
						{/if}
						{#if measures.measures.length > 0}<p class="text-xs text-ink-2">{t('gnocchi.sampleCount', { count: measures.measures.length })}</p>{/if}
					{/if}
					<ObservationTable model={observationView5} loaded renderNoMatches={false}>
{#snippet children(tableView)}
	{@const measureUnit = measures?.metric?.unit ?? selectedMetric?.unit ?? t('gnocchi.unitUnknown')}
<ResponsiveTable>
								{#snippet cards()}{#each tableView.rows as sample}<CompactResourceCard><time datetime={sample.timestamp}>{sample.timestamp}</time><p class="tabular-nums">{t('gnocchi.value')}: {String(sample.value)} · {measureUnit}</p><p class="tabular-nums">{t('gnocchi.nativeGrain')}: {String(sample.granularity)}</p></CompactResourceCard>
								{:else}{@render measuresPlaceholder()}{/each}{/snippet}
							<!-- Keyboard scroll region: focus is required to pan the nested TableShell. -->
							<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
							<div role="region" aria-label={t('gnocchi.measures')} tabindex="0" onkeydown={scrollTable}><TableShell density="compact"><table>
								<caption class="sr-only">{t('gnocchi.measures')} · {selectedMetric?.id}</caption>
								<thead><tr><TableColumnHeader view={tableView} columnKey="time" /><TableColumnHeader view={tableView} columnKey="grain" /><TableColumnHeader view={tableView} columnKey="value" /><TableColumnHeader view={tableView} columnKey="unit" /></tr></thead>
								<tbody>{#each tableView.rows as sample}<tr><td><time datetime={sample.timestamp}>{sample.timestamp}</time></td><td class="tabular-nums">{String(sample.granularity)}</td><td class="tabular-nums">{String(sample.value)}</td><td>{measureUnit}</td></tr>
								{:else}<TablePlaceholderRow colspan={4}>{@render measuresPlaceholder()}</TablePlaceholderRow>{/each}</tbody>
							</table></TableShell></div>
							</ResponsiveTable>
{/snippet}
</ObservationTable>
					{#if measures?.truncated}<Alert tone="warning">{t('gnocchi.samplesTruncated')}</Alert>{/if}
				{:else}<p class="text-sm text-ink-2">{t('gnocchi.selectMetric')}</p>{/if}
			</section>
		</div>
	{/if}
</PageShell>
