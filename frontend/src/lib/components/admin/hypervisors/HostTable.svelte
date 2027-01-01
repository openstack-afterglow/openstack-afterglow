<script lang="ts">
	import { SvelteSet } from 'svelte/reactivity';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import { formatNumber } from '$lib/utils/format';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import type { HostMetricKey } from '$lib/types/hostHealth';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { t as tc } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import HostCellPending from './HostCellPending.svelte';
	import HostMetricCell from './HostMetricCell.svelte';
	import HostRowDetail from './HostRowDetail.svelte';
	import SensorReadingCell from './SensorReadingCell.svelte';
	import { gpuSummary, sensorGap, sensorsOf, type GpuSummary } from './hostSensors';
	import { sensorValue } from './sensorValue';
	import HypervisorUsageBar from './HypervisorUsageBar.svelte';
	import HostProviderBadge from './HostProviderBadge.svelte';
	import type { HostProviders } from './hostProviders.svelte';
	import { t as tp } from '$lib/i18n/ns/host-providers';
	import { allocated, gpuFor, hostOverall, sendsHeartbeat, type HostRow, type HostSources, type HypervisorRow } from './hostInventory';

	let { rows, sources, providers, expectedRows, selectedId, onSelect }: {
		rows: HostRow[];
		sources: HostSources;
		providers: HostProviders;
		/** Rows to hold open while a source is loading, from the last visit. */
		expectedRows: number;
		selectedId: string | null;
		onSelect: (id: string) => void;
	} = $props();

	const uid = $props.id();
	/** Name, state, VMs, three allocated and five measured values. */
	const COLUMN_WIDTHS = [14.5, 12.5, 6, 8, 10.5, 8.5, 7.5, 7.5, 7.5, 8, 9.5];
	const COLUMN_COUNT = COLUMN_WIDTHS.length;
	const rowMetrics: HostMetricKey[] = ['cpu', 'memory', 'disk'];
	const metricKeys: HostMetricKey[] = [...rowMetrics, 'network_rx', 'network_tx'];
	// Any native id of a host keeps its row open, whichever source answers first and through every refresh.
	const opened = new SvelteSet<string>();
	const isOpen = (row: HostRow) => row.ids.some((id) => opened.has(id));
	function toggle(row: HostRow) {
		if (isOpen(row)) for (const id of row.ids) opened.delete(id);
		else for (const id of row.ids) opened.add(id);
	}

	const metricReady = (row: HostRow) => sources.verified && row.observation?.reachability.status === 'up';
	const worst = (row: HostRow, kind: 'reachability' | 'heartbeat') => {
		if (!sources.verified) return 'unknown';
		const states = row.observations.filter((host) => kind === 'reachability' || sendsHeartbeat(host)).map((host) => host[kind].status);
		return states.includes('down') ? 'down' : states.length && states.every((state) => state === 'up') ? 'up' : 'unknown';
	};
	const serviceText = (row: HostRow) => {
		if (!row.observations.some(sendsHeartbeat)) return t('hostTable.notReported');
		const state = worst(row, 'heartbeat');
		return t(state === 'unknown' ? 'hostTable.overall.unknown' : `hostTable.signal.service.${state}`);
	};
	const gpuOf = (row: HostRow) => row.allocation ? gpuFor(row.allocation, sources.gpu) : null;
	const gpuModels = (row: HostRow) => gpuOf(row)?.host?.gpu_groups.map((group) => group.device_name) ?? [];
	const vcpuOf = (row: HypervisorRow) => allocated(row.vcpus_used, row.vcpus_allowed, row.vcpus);
	const ramOf = (row: HypervisorRow) => allocated(row.memory_used_mb, row.memory_allowed_mb, row.memory_size_mb);
	const cpuTemperature = (row: HostRow) => sensorGap(sources, 'temperature') ? null : sensorsOf(row, sources.sensors.data)?.cpu?.value ?? null;
	const gpuReadings = (row: HostRow) => sensorGap(sources, 'gpu') ? null : gpuSummary(row, sources);
	const gib = (mb: number) => formatNumber(Math.round(mb / 1024));

	const columns = $derived<TableColumn<HostRow>[]>([
		{ key: 'name', label: t('hostHealth.host'), value: (row) => row.name, searchText: (row) => [row.address, row.allocation?.service_host, ...row.observations.flatMap((host) => [host.name, host.address])] },
		{ key: 'role', label: t('hostTable.column.role'), sortable: false, value: (row) => row.roles.map((role) => t(`hostHealth.role.${role}`)).join(', '), filterValues: (row) => row.roles.map((role) => t(`hostHealth.role.${role}`)) },
		{ key: 'provider', label: tp('hostProviders.label'), value: (row) => { const provider = row.allocation && providers.of(row.allocation.id); return provider && (provider.name ?? tp('hostProviders.platform')); }, searchText: (row) => [row.allocation && providers.of(row.allocation.id)?.domainId] },
		{ key: 'overall', label: t('hostTable.column.overall'), value: (row) => { const state = hostOverall(row, sources); return state && t(`hostTable.overall.${state}`); } },
		{ key: 'running_vms', label: t('hostTable.column.vms'), value: (row) => row.allocation?.running_vms, format: (value) => formatNumber(value as number) },
		{ key: 'vcpus_used', label: t('hostTable.column.vcpu'), value: (row) => row.allocation && vcpuOf(row.allocation)?.used, format: (value) => formatNumber(value as number) },
		{ key: 'memory_used_mb', label: t('hostTable.column.ram'), value: (row) => row.allocation && ramOf(row.allocation)?.used, format: (value) => `${gib(value as number)} GiB` },
		{ key: 'gpu_used', label: t('hostTable.column.gpu'), value: (row) => { const gpu = gpuOf(row); return gpu?.state === 'value' ? gpu.host!.gpu_used : null; }, format: (value) => formatNumber(value as number) },
		...metricKeys.map((key): TableColumn<HostRow> => ({
			key, label: t(`hostTable.column.${key}`),
			value: (row) => metricReady(row) ? row.observation!.metrics[key].value : null,
			format: (value) => key.startsWith('network') ? `${formatNumber(Math.round((value as number) / 1024))} KiB/s` : `${(value as number).toLocaleString(intlLocale(), { maximumFractionDigits: 1 })}%`,
		})),
		{ key: 'cpu_temperature', label: t('hostTable.column.cpu_temperature'), value: cpuTemperature, format: (value) => sensorValue(value as number, '°C') },
		{ key: 'gpu_load', label: t('hostTable.column.gpu_load'), value: (row) => gpuReadings(row)?.hottest, format: (value) => sensorValue(value as number, '°C') },
		{ key: 'state', label: t('hypervisors.connection.label'), value: (row) => row.allocation && t(row.allocation.state === 'up' ? 'hypervisors.connection.up' : 'hypervisors.connection.down') },
		{ key: 'status', label: t('hypervisors.scheduling.label'), value: (row) => row.allocation && t(row.allocation.status === 'enabled' ? 'hypervisors.scheduling.enabled' : 'hypervisors.scheduling.disabled') },
		{ key: 'probe', label: t('hostHealth.probe'), value: (row) => row.observations.length ? nodeText(row) : null },
		{ key: 'service', label: t('hostHealth.service'), value: (row) => row.observations.length ? serviceText(row) : null },
		{ key: 'cpu_model', label: t('hypervisors.cpuModel'), value: (row) => row.allocation?.cpu_model },
		{ key: 'gpu_model', label: t('hypervisors.table.gpuModel'), value: (row) => gpuModels(row).join(', ') || null, filterValues: gpuModels },
	]);
	const view = createTableView<HostRow>({
		rows: () => rows, columns: () => columns, locale: intlLocale,
	});

	const loading = $derived(sources.allocation === 'loading' || sources.observation === 'loading');
	const narrowed = $derived(Boolean(Object.keys(view.filters).length));
	const placeholders = $derived(loading && !narrowed ? Math.max(expectedRows - rows.length, rows.length ? 0 : 1) : 0);
	/** Keyed by their place in the table: hosts that arrive replace the first ones and leave the rest where they are. */
	const placeholderSlots = $derived(Array.from({ length: placeholders }, (_, index) => rows.length + index));
	/** Fills the real card, so a card that is still loading is exactly as tall as the one that replaces it. */
	const PENDING_ROW: HostRow = { key: '', ids: [], name: '', roles: [], address: null, allocation: null, observations: [], observation: null, gap: null };
	const awaits = (row: HostRow, source: 'allocation' | 'observation') => row === PENDING_ROW || sources[source] === 'loading';

	/** Why a cell has no allocated value. Never blank and never zero. */
	function allocationGap(row: HostRow): string {
		if (!sources.allocationKnown) return t('hostTable.sourceState.failed');
		if (!row.roles.includes('compute')) return t('hostTable.notApplicable');
		return t(row.gap === 'notAllocated' || row.gap === 'sharedServiceHost' ? `hostTable.gap.${row.gap}` : 'hostTable.overall.unknown');
	}
	function observationGap(row: HostRow): string {
		if (sources.observation !== 'current') return t(sources.observation === 'loading' ? 'hostTable.pendingObservation' : `hostTable.sourceState.${sources.observation}`);
		return t(row.gap ? `hostTable.gap.${row.gap}` : 'hostTable.overall.unknown');
	}
	/** An empty list proves there are no hosts only when neither source is missing. */
	const emptyText = $derived(rows.length ? tc('table.noMatches')
		: t(sources.allocation === 'current' && (sources.observation === 'current' || sources.observation === 'disabled') ? 'hypervisors.page.empty' : 'hostTable.emptyUnverified'));
	/** Rows flash only for a change of state or allocation; measurements move on every cycle. */
	const changeKey = (row: HostRow) => [row.allocation?.state, row.allocation?.status, row.allocation?.running_vms, row.allocation?.vcpus_used, row.allocation?.memory_used_mb, sources.verified && row.observations.map((host) => [host.reachability.status, host.heartbeat.status])];
	const nodeText = (row: HostRow) => { const state = worst(row, 'reachability'); return t(state === 'unknown' ? 'hostTable.overall.unknown' : `hostTable.signal.node.${state}`); };
	const DOT = { up: 'success', down: 'danger', unknown: 'neutral' } as const;
</script>

{#snippet signal(label: string, text: string, tone: 'success' | 'warning' | 'danger' | 'neutral')}
	<li class="signal-{tone}" title={`${label} ${text}`}><span class="signal-label">{label}</span> <span class="signal-text">{text}</span></li>
{/snippet}

{#snippet signals(row: HostRow)}
	{@const reach = worst(row, 'reachability')}
	{@const beat = worst(row, 'heartbeat')}
	<ul class="signals">
		{#if row.observations.length}
			{@render signal(t('hostTable.signal.node'), nodeText(row), DOT[reach])}
			{@render signal(t('hostTable.signal.service'), serviceText(row), DOT[beat])}
		{:else if awaits(row, 'observation')}
			<li><HostCellPending label={t('hostTable.pendingObservation')} /></li><li><HostCellPending label="" offset={3} /></li>
		{:else}
			{@render signal(t('hostTable.signal.node'), observationGap(row), 'neutral')}
			{@render signal(t('hostTable.signal.service'), t('hostTable.overall.unknown'), 'neutral')}
		{/if}
		{#if row.allocation}
			{@const up = row.allocation.state === 'up'}
			{@const allowed = row.allocation.status === 'enabled'}
			{@const current = sources.allocation === 'current'}
			{@const novaText = t(up ? 'hostTable.signal.up' : 'hostTable.signal.down')}
			{@const scheduleText = t(allowed ? 'hostTable.signal.allowed' : 'hostTable.signal.blocked')}
			{@render signal(t('hostTable.signal.nova'), current ? novaText : t('hostTable.lastKnownState', { state: novaText }), !current ? 'neutral' : up ? 'success' : 'danger')}
			{@render signal(t('hostTable.signal.scheduling'), current ? scheduleText : t('hostTable.lastKnownState', { state: scheduleText }), !current ? 'neutral' : allowed ? 'success' : 'warning')}
		{:else if awaits(row, 'allocation')}
			<li><HostCellPending label={t('hostTable.pendingAllocation')} offset={5} /></li><li><HostCellPending label="" offset={7} /></li>
		{:else if row.roles.includes('compute')}{@render signal(t('hostTable.signal.nova'), allocationGap(row), 'neutral')}{/if}
	</ul>
{/snippet}

{#snippet noAllocation(row: HostRow, offset: number)}
	{#if awaits(row, 'allocation')}<HostCellPending label={t('hostTable.pendingAllocation')} {offset} />
	{:else}<span class="block text-xs text-ink-2">{allocationGap(row)}</span>{/if}
{/snippet}

{#snippet share(value: { used: number; total: number } | null, text: string)}
	{#if value}<HypervisorUsageBar used={value.used} total={value.total} label={text} note={sources.allocation === 'current' ? '' : t('hostTable.lastKnown')} />
	{:else}<span class="block text-xs text-ink-2">{t('hostTable.notReported')}</span>{/if}
{/snippet}

{#snippet vcpuCell(row: HostRow)}
	{#if row.allocation}{@const value = vcpuOf(row.allocation)}{@render share(value, value ? `${formatNumber(value.used)} / ${formatNumber(value.total)}` : '')}
	{:else}{@render noAllocation(row, 1)}{/if}
{/snippet}
{#snippet ramCell(row: HostRow)}
	{#if row.allocation}{@const value = ramOf(row.allocation)}{@render share(value, value ? `${gib(value.used)} / ${gib(value.total)} GiB` : '')}
	{:else}{@render noAllocation(row, 2)}{/if}
{/snippet}
{#snippet gpuCell(row: HostRow)}
	{@const gpu = gpuOf(row)}
	{#if !gpu}{@render noAllocation(row, 3)}
	{:else if gpu.state === 'value'}<HypervisorUsageBar used={gpu.host!.gpu_used} total={gpu.host!.gpu_total} label={`${formatNumber(gpu.host!.gpu_used)} / ${formatNumber(gpu.host!.gpu_total)}`} note={`${sources.gpu.state === 'failed' || sources.gpu.state === 'stale' ? `${t('hostTable.lastKnown')} · ` : ''}${gpuModels(row).join(', ')}`} />
	{:else if gpu.state === 'loading'}<HostCellPending label={t('hostTable.pendingAllocation')} offset={3} />
	{:else}<span class="block text-xs text-ink-2">{t(gpu.state === 'none' ? 'hostTable.noGpu' : 'hostTable.sourceState.failed')}</span>{/if}
{/snippet}
{#snippet metricCell(row: HostRow, key: HostMetricKey, offset: number)}
	{#if row.observation}<HostMetricCell compact metric={row.observation.metrics[key]} verified={metricReady(row)} label={t(`hostTable.column.${key}`)} />
	{:else if awaits(row, 'observation')}<HostCellPending label={t('hostTable.pendingObservation')} {offset} />
	{:else}<span class="block text-xs text-ink-2">{observationGap(row)}</span>{/if}
{/snippet}
{#snippet plain(text: string, note = '')}<span class="block text-xs text-ink-2">{text}</span>{#if note}<span class="sensor-note" title={note}>{note}</span>{/if}{/snippet}
{#snippet temperatureCell(row: HostRow, offset: number)}
	{@const gap = row === PENDING_ROW ? 'loading' : sensorGap(sources, 'temperature')}
	{@const host = gap ? null : sensorsOf(row, sources.sensors.data)}
	{#if gap === 'loading'}<HostCellPending label={t('hostSensors.pending')} {offset} />
	{:else if gap}{@render plain(t(`hostTable.sourceState.${gap}`))}
	{:else if !host?.sensors.length}{@render plain(t('hostSensors.noExporter'))}
	{:else if !host.cpu}{@render plain(t('hostSensors.noCpuSensor'))}
	{:else}<SensorReadingCell compact value={host.cpu.value} unit="°C" series={host.cpu.series} label={t('hostTable.column.cpu_temperature')} />{/if}
{/snippet}
{#snippet gpuMeasured(gpu: GpuSummary)}
	{@const count = t('hostSensors.measured', { measured: gpu.measured, total: gpu.allocated })}
	<div class="sensor-pair">
		<SensorReadingCell compact value={gpu.hottest} unit="°C" series={gpu.temperatureSeries} label={t('hostSensors.hottest')} />
		<SensorReadingCell compact value={gpu.utilization} unit="%" series={gpu.utilizationSeries} label={t('hostSensors.averageUtilization')} />
	</div>
	<span class="sensor-note" title={`${t('hostSensors.hottest')} · ${t('hostSensors.averageUtilization')} · ${count}`}>{count}</span>
{/snippet}
{#snippet gpuLoadCell(row: HostRow, offset: number)}
	{@const gap = row === PENDING_ROW ? 'loading' : sensorGap(sources, 'gpu')}
	{@const gpu = gap ? null : gpuSummary(row, sources)}
	{#if !row.allocation}{@render noAllocation(row, offset)}
	{:else if gap === 'loading'}<HostCellPending label={t('hostSensors.pending')} {offset} />
	{:else if gap}{@render plain(t(`hostTable.sourceState.${gap}`))}
	{:else if !gpu}{@render plain(t('hostTable.noGpu'))}
	{:else if gpu.measured}{@render gpuMeasured(gpu)}
	{:else if gpu.allocated}{@render plain(t('hostSensors.noData'), gpu.reasons.length ? gpu.reasons.map((reason) => t(`hostSensors.reason.${reason}`)).join(' · ') : t('hostSensors.unattributed'))}
	{:else if gpu.free}{@render plain(t('hostSensors.idle'))}
	{:else}{@render plain(t('hostTable.overall.unknown'))}{/if}
{/snippet}
{#snippet hostName(row: HostRow)}
	{#if row === PENDING_ROW}<span class="host-name"><HostCellPending label="" /></span>
	{:else if row.allocation}<button type="button" class="host-name" title={row.name} onclick={() => onSelect(row.allocation!.id)}>{row.name}</button>
	{:else}<span class="host-name" title={row.name}>{row.name}</span>{/if}
{/snippet}
{#snippet identity(row: HostRow)}
	{#if row === PENDING_ROW}<span class="host-role w-full"><HostCellPending label="" offset={2} /></span>
	{:else}<span class="host-role" title={row.roles.map((role) => t(`hostHealth.role.${role}`)).join(' · ')}>{#if row.allocation}<HostProviderBadge {providers} hostId={row.allocation.id} />{' · '}{/if}{row.roles.map((role) => t(`hostHealth.role.${role}`)).join(' · ')}</span>
	{#if row.gap}<span class="host-gap" title={t(`hostTable.gap.${row.gap}`)}>{t(`hostTable.gap.${row.gap}`)}</span>{:else}<span class="host-address" title={row.address}>{row.address ?? '—'}</span>{/if}{/if}
{/snippet}
{#snippet card(row: HostRow)}
	<CompactResourceCard selected={selectedId !== null && selectedId === row.allocation?.id}>
		<div class="min-w-0">{@render hostName(row)}<div class="flex flex-wrap gap-x-2">{@render identity(row)}</div></div>
		{@render signals(row)}
		<div class="host-card-values">
			<section><h3>{t('hostTable.section.allocation')}</h3>
				<p>{t('hostTable.column.vms')}</p><div class="text-xs tabular-nums text-ink-0">{#if row.allocation}{formatNumber(row.allocation.running_vms)}{:else}{@render noAllocation(row, 0)}{/if}</div>
				<p>{t('hostTable.column.vcpu')}</p><div class="host-card-value">{@render vcpuCell(row)}</div>
				<p>{t('hostTable.column.ram')}</p><div class="host-card-value">{@render ramCell(row)}</div>
				<p>{t('hostTable.column.gpu')}</p><div class="host-card-value">{@render gpuCell(row)}</div>
			</section>
			<section><h3>{t('hostTable.section.observation')}</h3>
				{#each rowMetrics as key, index (key)}<p>{t(`hostTable.column.${key}`)}</p><div class="host-card-value">{@render metricCell(row, key, index + 4)}</div>{/each}
				<p>{t('hostTable.column.cpu_temperature')}</p><div class="host-card-value">{@render temperatureCell(row, 7)}</div>
				<p>{t('hostTable.column.gpu_load')}</p><div class="host-card-value">{@render gpuLoadCell(row, 8)}</div>
			</section>
		</div>
		{#snippet details()}{#if row !== PENDING_ROW}<HostRowDetail {row} {sources} {onSelect} />{/if}{/snippet}
	</CompactResourceCard>
{/snippet}

<TableControls {view} compact persistent />
<div class="host-table" aria-busy={loading}>
<ResponsiveTable>
	{#snippet cards()}
		{#each view.rows as row (row.key)}
			{@render card(row)}
		{/each}
		{#each placeholderSlots as slot (slot)}
			<div data-host-placeholder aria-hidden="true" inert>{@render card(PENDING_ROW)}</div>
		{/each}
		{#if !view.rows.length && !placeholders}<p class="py-4 text-sm text-ink-2">{emptyText}</p>{/if}
	{/snippet}
	<TableShell density="compact">
		<table aria-label={t('hostTable.title')} style="table-layout: fixed; min-width: 60rem;">
			<colgroup>{#each COLUMN_WIDTHS as width, index (index)}<col style="width: {width}%" />{/each}</colgroup>
			<thead><tr>
				<th scope="col" aria-sort={view.direction('name')}><TableColumnControl {view} columnKey="name" /><TableColumnControl {view} columnKey="role" /><TableColumnControl {view} columnKey="provider" /></th>
				{#each ['overall', 'running_vms', 'vcpus_used', 'memory_used_mb', 'gpu_used', ...rowMetrics, 'cpu_temperature', 'gpu_load'] as key (key)}<TableColumnHeader {view} columnKey={key} />{/each}
			</tr></thead>
			<tbody>
				{#each view.rows as row (row.key)}
					{@const open = isOpen(row)}
					<tr class="host-row" data-host={row.name} data-selected={selectedId !== null && selectedId === row.allocation?.id} in:rowEnter out:rowExit use:rowChanged={changeKey(row)}>
						<td><div class="host-cell">
							<button type="button" class="host-toggle" aria-expanded={open} aria-controls={open ? `${uid}-${row.key}` : undefined} aria-label={t(open ? 'hostTable.collapse' : 'hostTable.expand', { name: row.name })} onclick={() => toggle(row)}>
								<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d={open ? 'm3 6 5 5 5-5' : 'm6 3 5 5-5 5'} /></svg>
							</button>
							<div class="min-w-0">{@render hostName(row)}{@render identity(row)}</div>
						</div></td>
						<td>{@render signals(row)}</td>
						<td>{#if row.allocation}<span class="text-xs tabular-nums text-ink-0">{formatNumber(row.allocation.running_vms)}</span>{:else}{@render noAllocation(row, 0)}{/if}</td>
						<td>{@render vcpuCell(row)}</td>
						<td>{@render ramCell(row)}</td>
						<td>{@render gpuCell(row)}</td>
						{#each rowMetrics as key, index (key)}<td class:measured-start={index === 0}>{@render metricCell(row, key, index + 4)}</td>{/each}
						<td>{@render temperatureCell(row, 7)}</td>
						<td>{@render gpuLoadCell(row, 8)}</td>
					</tr>
					{#if open}<tr class="host-detail" id={`${uid}-${row.key}`}><td colspan={COLUMN_COUNT}><HostRowDetail {row} {sources} {onSelect} /></td></tr>{/if}
				{/each}
				{#each placeholderSlots as slot (slot)}
					<tr class="host-row" data-host-placeholder aria-hidden="true">{#each { length: COLUMN_COUNT } as _, column (column)}<td><HostCellPending label="" offset={slot * COLUMN_COUNT + column} /></td>{/each}</tr>
				{/each}
				{#if !view.rows.length && !placeholders}
					<TablePlaceholderRow colspan={COLUMN_COUNT}><p class="p-4 text-sm text-ink-2">{emptyText}</p></TablePlaceholderRow>
				{/if}
			</tbody>
		</table>
	</TableShell>
</ResponsiveTable>
</div>

<style>
	/* Four text lines, padding and the divider: a row has the same height while loading, loaded and failed. */
	.host-table .host-row.host-row > td { height: 4.8125rem; padding: 0.375rem 0.5rem; vertical-align: top; overflow-wrap: anywhere; }
	.host-table .host-detail.host-detail > td { height: auto; padding: 0.75rem 1rem 1rem 2.75rem; background: var(--color-surface-sunken); vertical-align: top; }
	.host-table :global(thead th) { padding-inline: 0; vertical-align: bottom; }
	/* Eleven narrow columns: a filter button drops below its title instead of covering the next column. */
	.host-table :global(thead .table-column-control) { flex-wrap: wrap; }
	.host-table :global(thead .table-column-control > .btn) { min-width: 0; padding-inline: 0.25rem; }
	.host-table :global(thead .column-label) { min-width: 0; overflow-wrap: anywhere; }
	.host-table .measured-start { border-left: 1px solid var(--color-line); }
	.host-cell { display: flex; align-items: flex-start; gap: 0.25rem; min-width: 0; }
	.host-toggle { display: inline-flex; flex: none; align-items: center; justify-content: center; width: 1.75rem; height: 1.75rem; margin-top: -0.25rem; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--color-ink-2); cursor: pointer; }
	.host-toggle:hover { background: var(--color-surface-raised); color: var(--color-ink-0); }
	.host-name { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; max-width: 100%; padding: 0; border: 0; background: transparent; color: var(--color-ink-0); font-family: var(--font-mono); font-size: 0.75rem; line-height: 1rem; text-align: left; overflow-wrap: anywhere; }
	button.host-name { cursor: pointer; text-decoration: underline; text-decoration-color: var(--color-line-2); text-underline-offset: 0.2em; }
	button.host-name:hover { text-decoration-color: currentColor; }
	.host-toggle:focus-visible, .host-name:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.host-role, .host-address, .host-gap { display: block; min-width: 0; max-width: 100%; overflow: hidden; font-size: 0.75rem; line-height: 1rem; color: var(--color-ink-2); text-overflow: ellipsis; white-space: nowrap; }
	.host-address { font-family: var(--font-mono); }
	.host-gap { color: var(--color-state-warning-text); }
	.signals { margin: 0; padding: 0; list-style: none; font-size: 0.75rem; line-height: 1rem; color: var(--color-ink-1); }
	/* One line per signal in every language; the full text is in the tooltip and the opened row. */
	.signals li { position: relative; padding-left: 0.75rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.signals li[class]::before { content: ''; position: absolute; left: 0; top: 0.3125rem; width: 0.375rem; height: 0.375rem; border-radius: 50%; background: currentColor; }
	.signal-label { color: var(--color-ink-2); }
	.signal-success::before { color: var(--color-state-success); }
	.signal-warning::before, .signal-warning .signal-text { color: var(--color-state-warning-text); }
	.signal-danger::before, .signal-danger .signal-text { color: var(--color-state-danger-text); }
	.signal-neutral::before, .signal-neutral .signal-text { color: var(--color-ink-2); }
	.sensor-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.375rem; }
	.sensor-note { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; font-size: 0.75rem; line-height: 1rem; color: var(--color-ink-2); }
	.host-card-values { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
	.host-card-values section { min-width: 0; }
	/* Value, bar or trend, and note: every state of a value takes the same place. */
	.host-card-value { min-height: 3rem; }
	.host-card-values h3 { margin: 0 0 0.25rem; font-size: 0.75rem; font-weight: 500; color: var(--color-ink-0); }
	.host-card-values p { margin-top: 0.375rem; font-size: 0.75rem; color: var(--color-ink-2); }
	@media (max-width: 1023px) { .host-name { display: block; min-height: 2.75rem; } .signals { min-height: 4rem; } }
	@media (pointer: coarse) { .host-toggle { width: 2.75rem; height: 2.75rem; margin-top: 0; } }
	@media (forced-colors: active) { .host-toggle:focus-visible, .host-name:focus-visible { outline: 2px solid CanvasText; } .signals li[class]::before { background: CanvasText; } }
</style>
