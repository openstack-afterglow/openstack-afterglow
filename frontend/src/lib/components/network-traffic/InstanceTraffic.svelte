<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { t } from '$lib/i18n/ns/instance-traffic';
	import { Button, Card, LoadingState, SelectInput, Spark, StatTile, ToggleGroup } from '$lib/components/ui';
	import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import type { ChartSpec } from '$lib/components/charts/types';
	import TrafficPanel from './TrafficPanel.svelte';
	import TrafficRanking, { type RankingRow } from './TrafficRanking.svelte';
	import { createTrafficPanels } from '$lib/stores/networkTraffic.svelte';
	import { trafficCountryName } from '$lib/utils/trafficFormat';
	import {
		axisTime, EMPTY_FILTERS, formatBytes, formatCount, fullTime, serviceLabel, SPLIT_KEYS, sumBytes, trafficQuery,
		type SplitKey, type TrafficSplit,
	} from '$lib/utils/networkTraffic';
	import {
		TRAFFIC_RANGES, type TrafficFilters, type TrafficNumbers, type TrafficRange, type TrafficReports, type TrafficSection,
		type TrafficTargets,
	} from '$lib/types/networkTraffic';

	interface Props {
		/** Account, project or recorded view: other numbers belong to another owner. */
		owner: string;
		targets: TrafficTargets;
		read: <K extends TrafficSection>(section: K, query: string) => Promise<TrafficReports[K]>;
		instanceId?: string;
		networkId?: string;
	}
	let { owner, targets, read, instanceId = '', networkId = '' }: Props = $props();

	const store = createTrafficPanels((section, query) => read(section, query));
	const panels = store.panels;
	let range = $state<TrafficRange>('24h');
	let split = $state<TrafficSplit>('direction');
	let filters = $state<TrafficFilters>({ ...EMPTY_FILTERS, ...untrack(() => ({ instance_id: instanceId, network_id: networkId })) });
	let moreFilters = $state(false);
	const query = $derived(trafficQuery(range, filters));
	const reload = () => { void store.load(owner, query); };

	$effect(() => {
		const [who, question] = [owner, query];
		untrack(() => { void store.load(who, question); });
		// Nodes report once a minute; asking more often shows nothing new.
		const timer = setInterval(() => { if (!document.hidden) void store.load(who, question); }, 60_000);
		return () => clearInterval(timer);
	});
	onDestroy(store.stop);

	const instanceNames = $derived(new Map(targets.instances.map(one => [one.id, one.name])));
	const networkNames = $derived(new Map(targets.networks.map(one => [one.id, one.name])));
	const instanceOptions = $derived([
		{ value: '', label: t('filters.allInstances') },
		...targets.instances.filter(one => !filters.network_id || one.network_ids.includes(filters.network_id))
			.map(one => ({ value: one.id, label: one.name, description: one.network_ids.map(id => networkNames.get(id) ?? id).join(', ') })),
	]);
	const networkOptions = $derived([
		{ value: '', label: t('filters.allNetworks') },
		...targets.networks.map(one => ({
			value: one.id, label: one.name,
			description: one.shared ? t('filters.sharedNetwork', { count: one.instances }) : t('filters.network', { count: one.instances }),
		})),
	]);

	function set(key: keyof TrafficFilters, value: string) { filters = { ...filters, [key]: value }; }
	function setNetwork(id: string) {
		const kept = targets.instances.find(one => one.id === filters.instance_id);
		filters = { ...filters, network_id: id, instance_id: id && kept && !kept.network_ids.includes(id) ? '' : filters.instance_id };
	}
	const chips = $derived([
		...(filters.peer ? [{ key: 'peer' as const, text: t('chips.peer', { value: filters.peer }) }] : []),
		...(filters.port ? [{ key: 'port' as const, text: t('chips.port', { value: filters.port }) }] : []),
		...(filters.country ? [{ key: 'country' as const, text: t('chips.country', { value: trafficCountryName(filters.country) }) }] : []),
	]);
	const narrowed = $derived(Object.entries(filters).some(([key, value]) => value && key !== 'instance_id' && key !== 'network_id'));

	const overview = $derived(panels.overview.data);
	const series = $derived(overview?.series ?? []);
	const seconds = $derived(overview ? Math.max(1, overview.until - Math.max(overview.since, overview.first_observed_at ?? overview.since)) : 1);
	const cards = $derived.by(() => {
		const totals = overview?.totals;
		const of = (pick: (row: TrafficNumbers) => number) => ({ value: totals ? pick(totals) : undefined, points: series.map(pick) });
		return [
			{ id: 'bytes', label: t('cards.bytes'), color: 'var(--color-chart-1)', format: formatBytes, ...of(sumBytes),
				note: totals ? t('cards.rate', { value: `${formatBytes((sumBytes(totals) * 8) / seconds).replace(/B$/, 'b')}/s` }) : '' },
			{ id: 'in', label: t('cards.in'), color: 'var(--color-chart-1)', format: formatBytes, ...of(row => row.in_bytes) },
			{ id: 'out', label: t('cards.out'), color: 'var(--color-chart-2)', format: formatBytes, ...of(row => row.out_bytes) },
			{ id: 'packets', label: t('cards.packets'), color: 'var(--color-chart-3)', format: formatCount, ...of(row => row.in_packets + row.out_packets) },
			{ id: 'flows', label: t('cards.flows'), color: 'var(--color-chart-4)', format: formatCount, ...of(row => row.flows) },
			{ id: 'unanswered', label: t('cards.unanswered'), color: 'var(--color-chart-5)', format: formatCount, ...of(row => row.unanswered),
				note: totals ? t('cards.resets', { value: formatCount(totals.resets) }) : '' },
		];
	});

	const COLORS = ['var(--color-chart-1)', 'var(--color-chart-2)', 'var(--color-chart-3)', 'var(--color-chart-4)'];
	const splitLabel = (key: SplitKey): string => t(`split.${key}`);
	const splitKeys = $derived(SPLIT_KEYS[split] as readonly SplitKey[]);
	const stacked = $derived<ChartSpec>({
		kind: 'bar', stacked: true, xKey: 'at',
		data: series.map(point => ({ at: String(point.at), ...Object.fromEntries(splitKeys.map(key => [key, point[key]])) })),
		series: splitKeys.map((key, index) => ({ key, label: splitLabel(key), color: COLORS[index] })),
		formatValue: formatBytes,
		formatCategory: (value, context) => (context === 'axis' ? axisTime(Number(value), range) : fullTime(Number(value))),
	});
	const connections = $derived<ChartSpec>({
		kind: 'time-series', xKey: 'at', data: series.map(point => ({ at: point.at * 1000, flows: point.flows, unanswered: point.unanswered, resets: point.resets })),
		series: [
			{ key: 'flows', label: t('cards.flows'), color: 'var(--color-chart-4)', area: true },
			{ key: 'unanswered', label: t('cards.unanswered'), color: 'var(--color-chart-5)' },
			{ key: 'resets', label: t('connections.resets'), color: 'var(--color-chart-3)', dashed: true },
		],
		formatValue: formatCount, formatAxisTime: at => axisTime(at / 1000, range), formatTime: at => fullTime(at / 1000), timeTickCount: 4,
	});

	const row = (key: string, label: string, numbers: TrafficNumbers, detail?: string): RankingRow => ({ key, label, detail, value: sumBytes(numbers), text: formatBytes(sumBytes(numbers)) });
	const rest = (key: string, label: string, numbers: TrafficNumbers): RankingRow => ({ ...row(key, label, numbers), rest: true });
	const total = (parts: TrafficNumbers[]) => parts.reduce((sum, part) => sum + sumBytes(part), 0);

	const peers = $derived(panels.peers.data);
	const peerRows = $derived(peers ? [
		...peers.items.map(one => row(one.address, one.address, one, one.scope === 'internal' ? t('split.internal') : one.country ? trafficCountryName(one.country) : '')),
		rest('rest', t('list.others', { count: peers.count - peers.items.length }), peers.rest),
		rest('unlisted', t('list.unlisted'), peers.unlisted),
	] : []);
	const services = $derived(panels.services.data);
	const serviceRows = $derived(services ? [
		...services.items.map(one => row(one.service, serviceLabel(one), one, one.side ? t(`side.${one.side}`) : t('side.unknown'))),
		rest('rest', t('list.others', { count: services.count - services.items.length }), services.rest),
	] : []);
	const servicePort = $derived(services?.items.find(one => filters.port && String(one.port) === filters.port)?.service ?? '');
	const distribution = $derived(panels.distribution.data);
	const countryRows = $derived((distribution?.countries.items ?? []).map(one => row(one.country, trafficCountryName(one.country), one)));
	const groups = $derived(distribution ? [
		{ key: 'protocol' as const, title: t('split.protocolTitle'), rows: distribution.protocols.items.map(one => row(one.name, splitLabel(one.name), one)) },
		{ key: 'family' as const, title: t('split.familyTitle'), rows: distribution.families.items.filter(one => one.name !== 'other').map(one => row(one.name === 'ipv4' ? '4' : '6', splitLabel(one.name as SplitKey), one)) },
		{ key: 'scope' as const, title: t('split.scopeTitle'), rows: distribution.scopes.items.map(one => row(one.name, splitLabel(one.name), one)) },
	] : []);
	const places = $derived(panels.instances.data);
	const instanceRows = $derived((places?.instances.items ?? []).map(one => row(one.instance_id, instanceNames.get(one.instance_id) ?? one.instance_id, one)));
	const networkRows = $derived((places?.networks.items ?? []).map(one => row(one.network_id, networkNames.get(one.network_id) ?? one.network_id, one)));
	const latestAt = $derived(overview?.series.at(-1)?.at);
</script>

<div class="traffic">
	<Card padding="sm" class="filter-card">
		<div class="filters" class:more={moreFilters} data-tour="instance-traffic-filters">
			<div class="wide"><SearchSelect id="traffic-network" value={filters.network_id} options={networkOptions} ariaLabel={t('filters.networkLabel')} onchange={setNetwork} /></div>
			<div class="wide"><SearchSelect id="traffic-instance" value={filters.instance_id} options={instanceOptions} ariaLabel={t('filters.instanceLabel')} onchange={value => set('instance_id', value)} /></div>
			<div class="extra"><SelectInput value={filters.direction} ariaLabel={t('filters.direction')} onchange={event => set('direction', (event.currentTarget as HTMLSelectElement).value)}>
				<option value="">{t('filters.bothDirections')}</option><option value="in">{t('split.in_bytes')}</option><option value="out">{t('split.out_bytes')}</option>
			</SelectInput></div>
			<div class="extra"><SelectInput value={filters.family} ariaLabel={t('split.familyTitle')} onchange={event => set('family', (event.currentTarget as HTMLSelectElement).value)}>
				<option value="">IPv4 · IPv6</option><option value="4">IPv4</option><option value="6">IPv6</option>
			</SelectInput></div>
			<div class="extra"><SelectInput value={filters.protocol} ariaLabel={t('split.protocolTitle')} onchange={event => set('protocol', (event.currentTarget as HTMLSelectElement).value)}>
				<option value="">{t('filters.allProtocols')}</option>{#each ['tcp', 'udp', 'icmp', 'other'] as const as name (name)}<option value={name}>{splitLabel(name)}</option>{/each}
			</SelectInput></div>
			<div class="extra"><SelectInput value={filters.scope} ariaLabel={t('split.scopeTitle')} onchange={event => set('scope', (event.currentTarget as HTMLSelectElement).value)}>
				<option value="">{t('filters.allScopes')}</option><option value="external">{t('split.external')}</option><option value="internal">{t('split.internal')}</option>
			</SelectInput></div>
			<Button variant="secondary" size="sm" class="more-button" ariaExpanded={moreFilters} onclick={() => { moreFilters = !moreFilters; }}>{t('filters.more')}</Button>
			<ToggleGroup value={range} options={TRAFFIC_RANGES.map(value => ({ value, label: t(`range.${value}`) }))} ariaLabel={t('filters.range')} onchange={value => { range = value as TrafficRange; }} />
		</div>
		{#if chips.length || narrowed}
			<div class="chips">
				{#each chips as chip (chip.key)}<Button variant="secondary" size="xs" ariaLabel={t('chips.remove', { name: chip.text })} onclick={() => set(chip.key, '')}>{chip.text} ✕</Button>{/each}
				<Button variant="link" size="xs" onclick={() => { filters = { ...EMPTY_FILTERS, instance_id: filters.instance_id, network_id: filters.network_id }; }}>{t('chips.clear')}</Button>
			</div>
		{/if}
	</Card>

	<section class="cards" aria-label={t('cards.title')} aria-busy={panels.overview.loading} data-tour="instance-traffic-cards">
		{#each cards as card (card.id)}
			<StatTile label={card.label} value={card.value} format={card.format} loading={panels.overview.loading} accent="neutral" compact>
				{#snippet footer()}
					<div class="spark">
						{#if card.points.length > 1}
							<Spark data={card.points} height={28} color={card.color} />
							<p>{card.note || t('cards.extent', { min: card.format(Math.min(...card.points)), max: card.format(Math.max(...card.points)) })}</p>
						{/if}
					</div>
				{/snippet}
			</StatTile>
		{/each}
	</section>

	{#if overview && !series.length && !panels.overview.loading}
		<Card><p class="quiet">{narrowed || filters.instance_id || filters.network_id ? t('state.noMatch') : t('state.noneYet')}</p></Card>
	{/if}

	<div class="grid">
		<TrafficPanel class="span-2" title={t('chart.title')} hint={latestAt && overview ? t('chart.step', { minutes: overview.step_seconds / 60 }) : ''} loading={panels.overview.loading} hasData={!!overview} error={panels.overview.error} minHeight="17rem" onretry={reload}>
			{#snippet actions()}
				<ToggleGroup size="xs" value={split} ariaLabel={t('split.label')} options={(['direction', 'family', 'protocol', 'scope'] as const).map(value => ({ value, label: t(`split.${value}Title`) }))} onchange={value => { split = value as TrafficSplit; }} />
			{/snippet}
			{#if series.length}
				<div data-tour="instance-traffic-chart"><BklitChart spec={stacked} height={236} label={t('chart.title')} /></div>
				<ul class="legend">{#each splitKeys as key, index (key)}<li><span style:background={COLORS[index]} aria-hidden="true"></span>{splitLabel(key)} <b>{formatBytes(series.reduce((sum, point) => sum + point[key], 0))}</b></li>{/each}</ul>
			{:else}<p class="quiet">{t('state.none')}</p>{/if}
		</TrafficPanel>

		<TrafficPanel title={t('connections.title')} hint={t('connections.hint')} loading={panels.overview.loading} hasData={!!overview} error={panels.overview.error} minHeight="17rem" onretry={reload}>
			{#if series.length}
				<BklitChart spec={connections} height={236} label={t('connections.title')} />
				<ul class="legend">
					<li><span style:background="var(--color-chart-4)" aria-hidden="true"></span>{t('cards.flows')}</li>
					<li><span style:background="var(--color-chart-5)" aria-hidden="true"></span>{t('cards.unanswered')}</li>
					<li><span class="dashed" aria-hidden="true"></span>{t('connections.resets')}</li>
				</ul>
			{:else}<p class="quiet">{t('state.none')}</p>{/if}
		</TrafficPanel>

		<TrafficPanel title={t('peers.title')} hint={peers ? t('peers.hint', { count: formatCount(peers.count) }) : ''} loading={panels.peers.loading} hasData={!!peers} error={panels.peers.error} onretry={reload}>
			<TrafficRanking label={t('peers.title')} rows={peerRows} total={peers ? total([...peers.items, peers.rest, peers.unlisted]) : 0} mono selected={filters.peer} onselect={value => set('peer', value)} />
		</TrafficPanel>
		<TrafficPanel title={t('services.title')} hint={t('services.hint')} loading={panels.services.loading} hasData={!!services} error={panels.services.error} onretry={reload}>
			<TrafficRanking label={t('services.title')} rows={serviceRows} total={services ? total([...services.items, services.rest]) : 0} color="var(--color-chart-2)" selected={servicePort}
				onselect={value => set('port', value ? String(services?.items.find(one => one.service === value)?.port ?? '') : '')} />
		</TrafficPanel>
		<TrafficPanel title={t('countries.title')} hint={t('countries.hint')} loading={panels.distribution.loading} hasData={!!distribution} error={panels.distribution.error} onretry={reload}>
			<TrafficRanking label={t('countries.title')} rows={countryRows} total={distribution ? total([...distribution.countries.items, distribution.countries.rest]) : 0} color="var(--color-chart-3)" selected={filters.country} onselect={value => set('country', value === 'XX' ? '' : value)}
				empty={distribution?.geo_source === 'offline_mmdb' ? t('state.none') : t('countries.unavailable')} />
			{#if distribution?.geo_attribution}<p class="source">{distribution.geo_attribution}</p>{/if}
		</TrafficPanel>

		<TrafficPanel title={t('instances.title')} hint={t('instances.hint')} loading={panels.instances.loading} hasData={!!places} error={panels.instances.error} onretry={reload}>
			<TrafficRanking label={t('instances.title')} rows={instanceRows} total={places ? total([...places.instances.items, places.instances.rest]) : 0} selected={filters.instance_id} onselect={value => set('instance_id', value)} />
		</TrafficPanel>
		<TrafficPanel title={t('networks.title')} hint={t('networks.hint')} loading={panels.instances.loading} hasData={!!places} error={panels.instances.error} onretry={reload}>
			<TrafficRanking label={t('networks.title')} rows={networkRows} total={places ? total([...places.networks.items, places.networks.rest]) : 0} color="var(--color-chart-4)" selected={filters.network_id} onselect={setNetwork} />
		</TrafficPanel>
		<TrafficPanel title={t('distribution.title')} loading={panels.distribution.loading} hasData={!!distribution} error={panels.distribution.error} onretry={reload}>
			{#each groups as group (group.key)}
				<h3>{group.title}</h3>
				<TrafficRanking label={group.title} rows={group.rows} total={group.rows.reduce((sum, one) => sum + one.value, 0)} color="var(--color-chart-2)" selected={filters[group.key]} onselect={value => set(group.key, value)} />
			{/each}
		</TrafficPanel>
	</div>

	{#if overview}
		<p class="source">
			{t('footer.scope')}{#if latestAt} {t('footer.updated', { time: fullTime(overview.until) })}{/if}
			{#if overview.ports_truncated} {t('footer.truncated')}{/if}
			<Button variant="link" size="xs" onclick={reload}>{t('action.refresh')}</Button>
		</p>
	{:else if panels.overview.loading}<LoadingState variant="control" label={t('cards.title')} />{/if}
</div>

<style>
	.traffic { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75rem; }
	.traffic :global(.filter-card) { overflow: visible; }
	.filters { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
	.wide { flex: 1 1 12rem; min-width: 0; }
	.extra { flex: 0 1 8.5rem; min-width: 7rem; }
	.filters :global(.more-button) { display: none; }
	.chips { display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem; margin-top: 0.5rem; }
	.cards { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0.75rem; }
	.spark { min-height: 3.125rem; margin-top: 0.375rem; }
	.spark p { margin-top: 0.125rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--type-support); color: var(--color-ink-2); }
	.grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.75rem; }
	.grid :global(.span-2) { grid-column: span 2; }
	.legend { display: flex; flex-wrap: wrap; gap: 0.25rem 1rem; margin: 0.5rem 0 0; padding: 0; list-style: none; font-size: var(--type-support); color: var(--color-ink-1); }
	.legend li { display: inline-flex; align-items: center; gap: 0.375rem; }
	.legend span { width: 0.625rem; height: 0.625rem; border-radius: 2px; }
	.legend .dashed { height: 0; border-top: 2px dashed var(--color-chart-3); border-radius: 0; }
	.legend b { font-weight: 600; font-variant-numeric: tabular-nums; color: var(--color-ink-0); }
	h3 { margin: 0.5rem 0 0.25rem; font-size: var(--type-support); font-weight: 600; color: var(--color-ink-2); }
	h3:first-child { margin-top: 0; }
	.quiet { padding-block: 1.5rem; text-align: center; color: var(--color-ink-2); font-size: var(--type-body); }
	.source { font-size: var(--type-support); color: var(--color-ink-2); }
	@media (max-width: 1279px) {
		.cards { grid-template-columns: repeat(3, minmax(0, 1fr)); }
		.grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
	}
	@media (max-width: 767px) {
		.cards { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.5rem; }
		.grid { grid-template-columns: minmax(0, 1fr); }
		.grid :global(.span-2) { grid-column: auto; }
		.wide { flex-basis: 100%; }
		.extra { display: none; flex: 1 1 8rem; }
		.more .extra { display: block; }
		.filters :global(.more-button) { display: inline-flex; }
	}
</style>
