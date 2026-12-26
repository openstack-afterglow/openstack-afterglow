<script lang="ts">
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tableT } from '$lib/i18n/ns/common';
	import type { InfrastructureTopologySnapshot, SwitchPort, TopologySelection } from '$lib/types/infrastructureTopology';
	import type { InfrastructureTopologyController } from '$lib/stores/infrastructureTopologyController.svelte';
	import { t } from '$lib/i18n/ns/infra-topology';
	import { t as tp } from '$lib/i18n/ns/physical-ports';
	import PortStrip from '$lib/components/physical/PortStrip.svelte';
	import PortPill from '$lib/components/physical/PortPill.svelte';
	import PortJack from '$lib/components/physical/PortJack.svelte';
	import { isActive, speedLabel } from '$lib/components/physical/ports';
	import type { PhysicalCableOverview } from '$lib/types/physicalPath';
	import type { DesignTone } from '$lib/design/tokens';
	import { hostAdjacency, switchAdjacency, type PortPeer } from './adjacency';
	import { switchHref } from '$lib/components/physical/pathModel';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import NicDetails from './NicDetails.svelte';
	import TraceDetails from './TraceDetails.svelte';
	import { buildPeerProbeEdges } from './evidence';
	import { naturalId, type RadialGraph } from './radialGraph';
	import { edgeLabel, rateLabel, timestamp, windowLabel } from './presentation';
	let { ctrl, graph, snapshot, overview = null, onselect }: { ctrl: InfrastructureTopologyController; graph: RadialGraph; snapshot: InfrastructureTopologySnapshot; overview?: PhysicalCableOverview | null; onselect: (next: TopologySelection) => void } = $props();
	const node = $derived(ctrl.selection?.kind === 'node' ? graph.nodes.find(item => item.id === ctrl.selection?.id) : undefined);
	const edge = $derived(ctrl.selection?.kind === 'edge' ? graph.edges.find(item => item.id === ctrl.selection?.id) : undefined);
	const port = $derived(node?.portId ? snapshot.fabric.ports.find(item => item.id === node.portId) : ctrl.selection?.kind === 'node' && ctrl.selection.id.startsWith('port:') ? snapshot.fabric.ports.find(item => `port:${item.id}` === ctrl.selection?.id) : edge?.port);
	const device = $derived(snapshot.fabric.devices.find(item => item.id === (node?.deviceId ?? port?.device_id)));
	const host = $derived(snapshot.hosts.find(item => item.id === (node?.hostId ?? edge?.hostId)));
	const adjacent = $derived(graph.edges.filter(item => !item.membership && (item.source === node?.id || item.target === node?.id)));
	const probes = $derived(host ? buildPeerProbeEdges(snapshot.hosts, ctrl.verified).filter(probe => probe.source === host.id) : []);
	const activeTrace = $derived(host?.traces.some(trace => trace.status === 'queued' || trace.status === 'running') ?? false);
	const devicePorts = $derived(snapshot.fabric.ports.filter(item => item.device_id === device?.id).sort((a, b) => a.ifindex - b.ifindex || naturalId(a.id, b.id)));
	function currentRate(item: SwitchPort, value: number | null) { return ctrl.verified && item.state === 'fresh' ? value : null; }
	// Cable adjacency is evidence only (LLDP or an operator declaration); a port without evidence
	// stays "unknown peer". A declared-only switch has no polled device row but still lists its cables.
	const switchId = $derived(device?.id ?? (node?.kind === 'switch' && node.declared ? node.deviceId : undefined));
	const portRows = $derived(switchId ? switchAdjacency(snapshot, overview, switchId, ctrl.verified) : []);
	const cabledPorts = $derived(portRows.filter(row => row.peers.length));
	const nicRows = $derived(host ? hostAdjacency(snapshot, overview, host.id, ctrl.verified) : []);
	const TONE: Record<PortPeer['tone'], DesignTone> = { verified: 'success', declared: 'info', conflict: 'warning', down: 'danger', unknown: 'neutral' };
	function evidenceLabel(peer: PortPeer) {
		if (peer.conflict) return tp('cable.conflict');
		if (peer.tone === 'down') return tp('cable.down');
		return peer.evidence === 'lldp' ? `${tp('cable.verified')}${peer.tone === 'unknown' ? ` · ${t('state.stale')}` : ''}` : tp('cable.declared');
	}
	function peerText(peers: PortPeer[]) {
		return peers.map(peer => tp(peer.kind === 'switch' ? 'switch.uplinkTo' : 'switch.cabledTo', { peer: `${peer.owner} ${peer.port}` })).join(', ') || undefined;
	}
	function openPeer(peer: PortPeer) { if (graph.nodes.some(item => item.id === peer.nodeId)) onselect({ kind: 'node', id: peer.nodeId }); }

	const observationView0 = createObservationView(() => (port ? ['rx', 'tx'] : []), () => ([{ key: 'metric', label: t('metric'), value: row => row === 'rx' ? t('rx') : t('tx'), filterValues: row => [row], format: (_value, row) => row === 'rx' ? t('rx') : t('tx') }, { key: 'pps', label: t('workspace.pps'), value: row => currentRate(port!, row === 'rx' ? port!.rx_packets_per_second : port!.tx_packets_per_second) }, { key: 'bps', label: t('workspace.Bps'), value: row => currentRate(port!, row === 'rx' ? port!.rx_bytes_per_second : port!.tx_bytes_per_second) }]));
	const observationView1 = createObservationView(() => (edge?.flow ? edge.observations ?? [edge.flow] : []), () => ([{ key: 'host', label: t('workspace.reportingHost'), value: row => row.reporting_host_id }, { key: 'nic', label: t('nic'), value: row => row.interface }, { key: 'direction', label: t('workspace.direction'), value: row => row.direction }, { key: 'pps', label: t('workspace.pps'), value: row => ctrl.verified && row.state === 'fresh' ? row.packets_per_second : null }, { key: 'bps', label: t('workspace.Bps'), value: row => ctrl.verified && row.state === 'fresh' ? row.bytes_per_second : null }, { key: 'measurement', label: t('workspace.measurement'), value: row => row.captured_at }]));
	const observationView2 = createObservationView(() => (devicePorts), () => ([{ key: 'port', label: t('port'), value: row => row.name }, { key: 'state', label: t('operstate'), value: row => row.operstate }, { key: 'rx', label: t('rx'), value: row => currentRate(row, row.rx_packets_per_second) }, { key: 'tx', label: t('tx'), value: row => currentRate(row, row.tx_packets_per_second) }, { key: 'measurement', label: t('workspace.measurement'), value: row => row.captured_at }]));
</script>

{#snippet noMatches()}
	<p class="text-sm text-ink-2" role="status">{tableT('table.noMatches')}</p>
{/snippet}

{#snippet portsEmpty()}
	{#if devicePorts.length}
		{@render noMatches()}
	{:else}
		<Alert tone="info">{t('workspace.portUnknown')}</Alert>
	{/if}
{/snippet}

{#snippet peerList(peers: PortPeer[])}
	{#each peers as peer (peer.key)}
		<span class="wire wire-{peer.tone}" aria-hidden="true"></span>
		<button type="button" class="peer" data-peer-evidence={peer.evidence} onclick={() => openPeer(peer)}><PortPill owner={peer.owner} label={peer.port} speedMbps={peer.speedMbps} state={ctrl.verified || peer.evidence === 'operator_declared' ? (peer.operstate ?? 'unknown') : 'unknown'} /></button>
		<Pill tone={TONE[peer.tone]} size="xs">{evidenceLabel(peer)}</Pill>
		{#if peer.vlans}<span class="text-xs text-ink-2">VLAN {peer.vlans}</span>{/if}
	{:else}
		<span class="stub" aria-label={tp('cable.unknown')}><span class="stub-line" aria-hidden="true"></span><span class="text-xs text-ink-2">? {tp('cable.unknown')}</span></span>
	{/each}
{/snippet}

{#snippet portMetrics(item: SwitchPort)}
	<section class="space-y-3" aria-label={t('workspace.portRates')}>
		<h3 class="font-semibold">{item.name}</h3>
		<div class="flex flex-wrap gap-2"><Pill tone={ctrl.verified && item.state === 'fresh' ? 'success' : item.state === 'error' ? 'danger' : 'neutral'}>{t(`state.${ctrl.verified ? item.state : 'stale'}`)}</Pill><span class="text-xs">{t('operstate')}: {t(`workspace.operstate.${item.operstate}`)}</span></div>
		<p class="text-xs text-ink-2">IF-MIB · ifIndex {item.ifindex.toLocaleString(intlLocale(), { useGrouping: false })} · {windowLabel(item.window_seconds)} · {timestamp(item.captured_at)}</p>
		{#if item.reason}<p class="text-xs text-ink-2">{t(`workspace.reason.${item.reason}`)}</p>{/if}
		<p class="text-xs text-ink-2">{t('workspace.snmpNotice')}</p>
		<ObservationTable model={observationView0} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
			{#snippet cards()}{#each tableView.rows as direction}<CompactResourceCard><p class="font-medium">{direction === 'rx' ? t('rx') : t('tx')}</p><p>{rateLabel(currentRate(item, direction === 'rx' ? item.rx_packets_per_second : item.tx_packets_per_second), 'pps')}</p><p>{rateLabel(currentRate(item, direction === 'rx' ? item.rx_bytes_per_second : item.tx_bytes_per_second), 'Bps')}</p></CompactResourceCard>{:else}{@render noMatches()}{/each}{/snippet}
		<TableShell><table><caption>{t('workspace.portRates')}</caption><thead><tr><TableColumnHeader view={tableView} columnKey="metric" /><TableColumnHeader view={tableView} columnKey="pps" /><TableColumnHeader view={tableView} columnKey="bps" /></tr></thead><tbody>
			{#if tableView.rows.length === 0}<TablePlaceholderRow colspan={3}>{@render noMatches()}</TablePlaceholderRow>{/if}
			{#each tableView.rows as direction}<tr><th scope="row">{direction === 'rx' ? t('rx') : t('tx')}</th><td>{rateLabel(currentRate(item, direction === 'rx' ? item.rx_packets_per_second : item.tx_packets_per_second), 'pps')}</td><td>{rateLabel(currentRate(item, direction === 'rx' ? item.rx_bytes_per_second : item.tx_bytes_per_second), 'Bps')}</td></tr>{/each}
		</tbody></table></TableShell>
		</ResponsiveTable>
{/snippet}
</ObservationTable>
	</section>
{/snippet}

<section class="inspector" aria-label={t('workspace.inspector')}>
	<header><p class="text-xs text-ink-2">{t('workspace.inspector')}</p><h2 class="text-lg font-semibold break-all">{node?.label ?? port?.name ?? (edge ? t(`workspace.layer.${edge.layer}`) : t('workspace.select'))}</h2></header>
	{#if !ctrl.verified}<Alert tone="warning">{t('workspace.retained')}</Alert>{/if}
	{#if edge}
		<p class="text-sm break-all">{edgeLabel(edge, graph, 'pps')}</p>
		{#if edge.flow}
			{@const selectedFlow = edge.flow}
			{@const flowObservations = edge.observations ?? [selectedFlow]}
			<p class="text-xs text-ink-2">{t('workspace.flowNotice')}</p>
			<dl class="metadata"><div><dt>{t('workspace.reportingHost')}</dt><dd>{edge.flow.reporting_host_id}</dd></div><div><dt>{t('nic')}</dt><dd>{edge.flow.interface}</dd></div><div><dt>{t('captured')}</dt><dd>{timestamp(edge.flow.captured_at)}</dd></div><div><dt>{t('workspace.measurement')}</dt><dd>{t('workspace.skb')}</dd></div></dl>
			<p class="text-xs">{t(edge.receiverOnly ? 'workspace.receiver' : 'workspace.sender')} · {windowLabel(edge.flow.window_seconds)}</p>
			<ObservationTable model={observationView1} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
				{#snippet cards()}{#each tableView.rows as row (row.id)}<CompactResourceCard><div data-observation-id={row.id}><p class="font-medium">{row.reporting_host_id} · {row.interface}</p>{#if row.id === selectedFlow.id}<p>{t('workspace.drawn')}</p>{/if}</div><p>{t(row.direction === 'egress' ? 'workspace.sender' : 'workspace.receiver')} · {t(`state.${ctrl.verified ? row.state : 'stale'}`)}</p><p>{rateLabel(ctrl.verified && row.state === 'fresh' ? row.packets_per_second : null, 'pps')} · {rateLabel(ctrl.verified && row.state === 'fresh' ? row.bytes_per_second : null, 'Bps')}</p>{#snippet details()}<p>{t('workspace.skb')}</p><p>{windowLabel(row.window_seconds)} · {timestamp(row.captured_at)}</p>{#if row.reason}<p>{t(`workspace.reason.${row.reason}`)}</p>{/if}{/snippet}</CompactResourceCard>{:else}{@render noMatches()}{/each}{/snippet}
			<TableShell><table><caption>{t('workspace.observations')}</caption><thead><tr><TableColumnHeader view={tableView} columnKey="host" /><TableColumnHeader view={tableView} columnKey="nic" /><TableColumnHeader view={tableView} columnKey="direction" /><TableColumnHeader view={tableView} columnKey="pps" /><TableColumnHeader view={tableView} columnKey="bps" /><TableColumnHeader view={tableView} columnKey="measurement" /></tr></thead>
				<tbody>
					{#if tableView.rows.length === 0}<TablePlaceholderRow colspan={6}>{@render noMatches()}</TablePlaceholderRow>{/if}
					{#each tableView.rows as row (row.id)}<tr data-observation-id={row.id}><th scope="row">{row.reporting_host_id}{#if row.id === selectedFlow.id}<p class="text-xs">{t('workspace.drawn')}</p>{/if}</th><td>{row.interface}</td><td>{t(row.direction === 'egress' ? 'workspace.sender' : 'workspace.receiver')}</td><td>{rateLabel(ctrl.verified && row.state === 'fresh' ? row.packets_per_second : null, 'pps')}</td><td>{rateLabel(ctrl.verified && row.state === 'fresh' ? row.bytes_per_second : null, 'Bps')}</td><td>{t(`state.${ctrl.verified ? row.state : 'stale'}`)}{#if row.reason}<p class="text-xs">{t(`workspace.reason.${row.reason}`)}</p>{/if}<p class="text-xs">{windowLabel(row.window_seconds)}</p><p class="text-xs">{timestamp(row.captured_at)}</p></td></tr>{/each}
				</tbody>
			</table></TableShell>
			</ResponsiveTable>
{/snippet}
</ObservationTable>
		{/if}
		{#if edge.link}
			<p class="text-xs text-ink-2">{t('workspace.physicalNotice')}</p>
			{@const ends = [edge.link.source, edge.link.target].map((endpoint) => ({ endpoint, port: endpoint.kind === 'switch' ? snapshot.fabric.ports.find((item) => item.device_id === endpoint.id && item.name === endpoint.port) : undefined, nic: endpoint.kind === 'host' ? snapshot.hosts.find((item) => item.id === endpoint.id)?.observation?.interfaces.find((item) => item.name === endpoint.port) : undefined }))}
			<div class="flex flex-wrap items-center gap-2" role="group" aria-label={tp('topology.cableEnds')}>{#each ends as end, index (index)}{#if index}<span aria-hidden="true">↔</span>{/if}<PortPill owner={end.endpoint.kind === 'host' ? (snapshot.hosts.find((item) => item.id === end.endpoint.id)?.name ?? end.endpoint.id) : (snapshot.fabric.devices.find((item) => item.id === end.endpoint.id)?.name ?? end.endpoint.id)} label={end.endpoint.port} speedMbps={end.port?.speed_mbps ?? end.nic?.speed_mbps} state={end.port?.operstate ?? end.nic?.operstate ?? 'unknown'} />{/each}</div>
			<dl class="metadata"><div><dt>{t('sources')}</dt><dd>LLDP</dd></div><div><dt>{t('captured')}</dt><dd>{timestamp(edge.link.captured_at)}</dd></div><div><dt>{t('probeSource')}</dt><dd>{edge.link.source.id} · {edge.link.source.port}</dd></div><div><dt>{t('probeTarget')}</dt><dd>{edge.link.target.id} · {edge.link.target.port}</dd></div></dl>
			{#if !port}<Alert tone="info">{t('workspace.portUnknown')}</Alert>{/if}
			<div class="flex flex-wrap gap-2">{#each [edge.link.source, edge.link.target] as endpoint}<Button variant="secondary" onclick={() => onselect({ kind: 'node', id: endpoint.kind === 'host' ? `host:${endpoint.id}` : `switch:${endpoint.id}` })}>{endpoint.id}</Button>{/each}</div>
		{/if}
		{#if edge.link && edge.conflict}<Alert tone="warning">{tp('topology.conflictCable')}</Alert>{/if}
		{#if edge.cable && edge.evidence === 'operator_declared'}
			{@const cable = edge.cable}
			{@const nic = snapshot.hosts.find((item) => item.id === cable.host_id)?.observation?.interfaces.find((item) => item.name === cable.host_interface)}
			{@const declaredPort = snapshot.fabric.ports.find((item) => item.id === cable.switch_port_id)}
			<p class="text-xs text-ink-2">{tp('topology.declaredCable')}</p>
			{#if edge.conflict}<Alert tone="warning">{tp('topology.conflictCable')}</Alert>{/if}
			<div class="flex flex-wrap items-center gap-2" role="group" aria-label={tp('topology.cableEnds')}>
				<PortPill owner={snapshot.hosts.find((item) => item.id === cable.host_id)?.name ?? cable.host_id} label={cable.host_interface} speedMbps={nic?.speed_mbps} state={ctrl.verified ? (nic?.operstate ?? 'unknown') : 'unknown'} />
				<span aria-hidden="true">↔</span>
				<PortPill owner={graph.nodes.find((item) => item.id === `switch:${cable.switch_id}`)?.label ?? cable.switch_id} label={cable.switch_port} speedMbps={declaredPort?.speed_mbps} state={ctrl.verified ? (declaredPort?.operstate ?? 'unknown') : 'unknown'} />
				<Pill tone={edge.conflict ? 'warning' : 'info'} size="xs">{tp(edge.conflict ? 'cable.conflict' : 'cable.declared')}</Pill>
			</div>
			<dl class="metadata"><div><dt>{t('sources')}</dt><dd>{tp('source.declared')}</dd></div>{#if cable.vlans}<div><dt>{tp('switch.vlans')}</dt><dd>{cable.vlans}</dd></div>{/if}{#if cable.physical_network}<div><dt>{tp('topology.physnet')}</dt><dd>{cable.physical_network}</dd></div>{/if}{#if cable.note}<div><dt>{tp('topology.note')}</dt><dd>{cable.note}</dd></div>{/if}</dl>
			<div class="flex flex-wrap gap-2">{#each [`host:${cable.host_id}`, `switch:${cable.switch_id}`] as id (id)}<Button variant="secondary" onclick={() => onselect({ kind: 'node', id })}>{graph.nodes.find((item) => item.id === id)?.label ?? id}</Button>{/each}</div>
		{/if}
		{#if edge.probe}<p class="text-xs text-ink-2">{t('probeNotice')}</p><dl class="metadata"><div><dt>{t('ip')}</dt><dd>{edge.probe.address}:{edge.probe.port}</dd></div><div><dt>{t('probeTime')}</dt><dd>{timestamp(edge.probe.checked_at)}</dd></div><div><dt>{t('probeLatency')}</dt><dd>{edge.probe.latency_ms === null ? t('unknown') : t('rttValue', { value: edge.probe.latency_ms.toLocaleString(intlLocale(), { maximumFractionDigits: 2 }) })}</dd></div></dl>{#if edge.probe.error}<p>{t(`probeError.${edge.probe.error}`)}</p>{/if}{/if}
		{#if edge.route}<p class="text-xs text-ink-2">{t('workspace.routeNotice')}</p><dl class="metadata"><div><dt>{t('nic')}</dt><dd>{edge.route.interface}</dd></div><div><dt>{t('destination')}</dt><dd>{edge.route.destination}</dd></div><div><dt>{t('gateway')}</dt><dd>{edge.route.gateway ?? t('unknown')}</dd></div><div><dt>{t('metricPriority')}</dt><dd>{edge.route.metric?.toLocaleString(intlLocale()) ?? t('unknown')}</dd></div></dl>{/if}
	{/if}
	{#if device}
		{#if devicePorts.length}<div class="space-y-1"><p class="text-xs font-semibold text-ink-2">{tp('topology.chassis')}</p><PortStrip layout="rack" size="sm" ariaLabel={tp('switch.portsAria', { name: device.name })} selected={port ? port.id : null} ports={devicePorts.map((item) => ({ key: item.id, name: item.name, speedMbps: item.speed_mbps, state: item.operstate, active: isActive(item.rx_bytes_per_second, item.tx_bytes_per_second), description: peerText(portRows.find((row) => row.key === item.id)?.peers ?? []) }))} onselect={(item) => onselect({ kind: 'node', id: `port:${item.key}` })} /></div>{/if}
		{#if switchHref(device.id)}<Button variant="secondary" href={switchHref(device.id) ?? undefined}>{tp('topology.openSwitch')}</Button>{/if}
		<dl class="metadata"><div><dt>{t('system')}</dt><dd>{device.name}</dd></div><div><dt>{t('chassis')}</dt><dd>{device.chassis_id}</dd></div><div><dt>{t('workspace.fabric')}</dt><dd>{t(`workspace.fabricState.${snapshot.fabric.state}`)}</dd></div></dl>
		<p class="text-xs text-ink-2">{t('workspace.physicalNotice')} {t('workspace.snmpNotice')}</p>
		{#if port && !devicePorts.length}<Alert tone="info">{t('workspace.portUnknown')}</Alert>{/if}
	{/if}
	{#if node?.kind === 'switch' && node.declared}<div class="flex flex-wrap items-center gap-2"><Pill tone="info">{tp('source.declared')}</Pill><span class="text-xs text-ink-2">{tp('switch.declared')}</span></div>{/if}
	{#if switchId && !port}
		<section class="space-y-2" aria-label={tp('topology.adjacency')}>
			<h3 class="text-xs font-semibold text-ink-2">{tp('topology.adjacency')}</h3>
			<ul class="adjacency">
				{#each cabledPorts as row (row.key)}
					<li><PortPill label={row.name} speedMbps={row.port?.speed_mbps} state={ctrl.verified ? (row.port?.operstate ?? 'unknown') : 'unknown'} />{@render peerList(row.peers)}</li>
				{:else}
					<li class="text-xs text-ink-2">{tp('switch.noneEvidenced')}</li>
				{/each}
			</ul>
			{#if portRows.length > cabledPorts.length}<p class="text-xs text-ink-2">{tp('topology.uncabledPorts', { count: (portRows.length - cabledPorts.length).toLocaleString(intlLocale()) })}</p>{/if}
		</section>
	{/if}
	{#if port}{@render portMetrics(port)}{/if}
	{#if device && !port}<ObservationTable model={observationView2} renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
		{#snippet cards()}{#each tableView.rows as item (item.id)}<CompactResourceCard><Button variant="ghost" onclick={() => onselect({ kind: 'node', id: `port:${item.id}` })}>{item.name}</Button><p>{t('operstate')}: {t(`workspace.operstate.${item.operstate}`)} · {t(`state.${ctrl.verified ? item.state : 'stale'}`)}</p><dl class="grid grid-cols-2 gap-2"><div><dt>{t('rx')}</dt><dd>{rateLabel(currentRate(item, item.rx_packets_per_second), 'pps')}</dd></div><div><dt>{t('tx')}</dt><dd>{rateLabel(currentRate(item, item.tx_packets_per_second), 'pps')}</dd></div></dl>{#snippet details()}<p>{t('rx')}: {rateLabel(currentRate(item, item.rx_bytes_per_second), 'Bps')}</p><p>{t('tx')}: {rateLabel(currentRate(item, item.tx_bytes_per_second), 'Bps')}</p><p>{windowLabel(item.window_seconds)}</p>{#if item.reason}<p>{t(`workspace.reason.${item.reason}`)}</p>{/if}{/snippet}</CompactResourceCard>{:else}{@render portsEmpty()}{/each}{/snippet}
		<TableShell><table><caption>{t('workspace.ports')}</caption><thead><tr><TableColumnHeader view={tableView} columnKey="port" /><TableColumnHeader view={tableView} columnKey="state" /><TableColumnHeader view={tableView} columnKey="rx" /><TableColumnHeader view={tableView} columnKey="tx" /><TableColumnHeader view={tableView} columnKey="measurement" /></tr></thead><tbody>
		{#if tableView.rows.length === 0}<TablePlaceholderRow colspan={5}>{@render portsEmpty()}</TablePlaceholderRow>{/if}
		{#each tableView.rows as item (item.id)}<tr><th scope="row"><Button variant="ghost" onclick={() => onselect({ kind: 'node', id: `port:${item.id}` })}>{item.name}</Button></th><td>{t(`workspace.operstate.${item.operstate}`)}</td><td>{rateLabel(currentRate(item, item.rx_packets_per_second), 'pps')}<p>{rateLabel(currentRate(item, item.rx_bytes_per_second), 'Bps')}</p></td><td>{rateLabel(currentRate(item, item.tx_packets_per_second), 'pps')}<p>{rateLabel(currentRate(item, item.tx_bytes_per_second), 'Bps')}</p></td><td>{t(`state.${ctrl.verified ? item.state : 'stale'}`)}{#if item.reason}<p>{t(`workspace.reason.${item.reason}`)}</p>{/if}<p>{windowLabel(item.window_seconds)}</p></td></tr>{/each}
	</tbody></table></TableShell></ResponsiveTable>
{/snippet}
</ObservationTable>{/if}
	{#if adjacent.length}<section class="space-y-2"><h3 class="font-semibold">{t('workspace.related')}</h3>{#each adjacent as item (item.id)}<Button variant="ghost" class="w-full" onclick={() => onselect({ kind: 'edge', id: item.id })}>{edgeLabel(item, graph, 'pps')}</Button>{/each}</section>{/if}
	{#if node && (node.kind === 'gap' || node.kind === 'router' || node.kind === 'destination')}<p class="text-xs text-ink-2">{t('traceNotice')} {node.kind === 'gap' ? t('network.gapHelp') : t('network.shared')}</p>{/if}
	{#if host}
		<section class="space-y-4" aria-label={t('host')}>
			<div class="flex flex-wrap items-center gap-2"><h3 class="font-semibold font-mono break-all">{host.name}</h3><Pill tone={ctrl.verified && host.observation_state === 'fresh' ? 'success' : 'neutral'}>{t(`state.${ctrl.verified ? host.observation_state : 'stale'}`)}</Pill><span class="text-xs">{t(`role.${host.role}`)}</span></div>
			<dl class="metadata"><div><dt>{t('ip')}</dt><dd>{host.address ?? t('unknown')}</dd></div><div><dt>{t('reachability')}</dt><dd>{t(`state.${ctrl.verified ? host.reachability.status : 'unknown'}`)}</dd></div><div><dt>{t('heartbeat')}</dt><dd>{t(`state.${ctrl.verified ? host.heartbeat.status : 'unknown'}`)}</dd></div><div><dt>{t('captured')}</dt><dd>{timestamp(host.observation?.captured_at ?? null)}</dd></div><div><dt>{t('source.flows')}</dt><dd>{t(`state.${host.observation?.sources.flows ?? 'unmeasured'}`)}</dd></div></dl>
			{#if host.observation && ((host.observation.interfaces_omitted ?? 0) > 0 || (host.observation.evidence_omitted ?? 0) > 0)}<Alert tone="warning">{t('omittedNotice', { interfaces: (host.observation.interfaces_omitted ?? 0).toLocaleString(intlLocale()), evidence: (host.observation.evidence_omitted ?? 0).toLocaleString(intlLocale()) })}</Alert>{/if}
			{#if nicRows.length}
				<section class="space-y-2" aria-label={tp('host.nics')}>
					<h4 class="text-xs font-semibold text-ink-2">{tp('host.nics')} · {tp('topology.adjacency')}</h4>
					<p class="text-xs text-ink-2">{tp('section.help')}</p>
					<ul class="adjacency">
						{#each nicRows as row (row.nic.name)}
							<li>
								<PortJack name={row.nic.name} speedMbps={row.nic.speed_mbps} state={ctrl.verified && host.observation_state === 'fresh' ? row.nic.operstate : 'unknown'} active={ctrl.verified && host.observation_state === 'fresh' && isActive(row.nic.rates.rx_bytes, row.nic.rates.tx_bytes)} selected={ctrl.selectedNic === row.nic.name} size="sm" description={peerText(row.peers)} onselect={() => { ctrl.selectedNic = row.nic.name; }} />
								<span class="font-mono text-xs">{row.nic.name} <span class="text-ink-2">{speedLabel(row.nic.speed_mbps) ?? tp('speedUnknownShort')}</span></span>
								{@render peerList(row.peers)}
							</li>
						{/each}
					</ul>
				</section>
			{/if}
			{#if host.observation?.interfaces.length}<Field label={t('nic')} for="infra-nic"><SelectInput id="infra-nic" bind:value={ctrl.selectedNic}>{#each host.observation.interfaces as nic (nic.name)}<option value={nic.name}>{nic.name}</option>{/each}</SelectInput></Field><NicDetails {host} name={ctrl.selectedNic} verified={ctrl.verified} />{:else}<p class="text-sm text-ink-2">{t('noNics')}</p>{/if}
			<details><summary>{t('peers')} · {probes.length.toLocaleString(intlLocale())}</summary><p class="text-xs text-ink-2">{t('probeNotice')}</p>
				{#each probes as probe}<div class="probe-record"><strong>{probe.sourceName} → {probe.targetName}</strong><p class="font-mono">{probe.address}:{probe.port} · {t(`probe.${probe.status}`)}</p><p>{timestamp(probe.checked_at)} · {probe.latency_ms === null ? t('unknown') : t('rttValue', { value: probe.latency_ms.toLocaleString(intlLocale(), { maximumFractionDigits: 2 }) })}</p>{#if probe.error}<p>{t(`probeError.${probe.error}`)}</p>{/if}</div>{:else}<p>{t('probeEmpty')}</p>{/each}
			</details>
			<section aria-label={t('trace')} class="space-y-3"><h3 class="font-semibold">{t('trace')}</h3><p class="text-xs text-ink-2">{t('traceNotice')}</p>
				{#if !host.observer_configured}<Alert tone="warning">{t('observerNotConfigured')}</Alert>{/if}
				{#if ctrl.traceError}<Alert>{t(ctrl.traceError === 'unavailable' ? 'traceUnavailable' : ctrl.traceError)}</Alert>{/if}
				{#if snapshot.trace_targets.length}<form class="space-y-3" onsubmit={(event) => { event.preventDefault(); void ctrl.submitTrace(); }}><Field label={t('target')} for="infra-target"><SelectInput id="infra-target" bind:value={ctrl.target} disabled={ctrl.busy || !ctrl.verified || !host.observer_configured}>{#each snapshot.trace_targets as target}<option value={target}>{target}</option>{/each}</SelectInput></Field><Button type="submit" variant="primary" disabled={!ctrl.verified || ctrl.busy || activeTrace || !ctrl.target || !host.observer_configured}>{#if ctrl.busy}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{t(ctrl.busy ? 'submitting' : 'submit')}</Button></form>{:else}<p class="text-sm text-ink-2">{t('noTargets')}</p>{/if}
				<TraceDetails {host} verified={ctrl.verified} onselectnic={(nic) => { ctrl.selectedNic = nic; }} />
			</section>
		</section>
	{/if}
	{#if !node && !edge && !port}<p class="text-sm text-ink-2">{t('workspace.select')}</p>{/if}
</section>
<style>
	.inspector { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; min-width: 0; }
	.metadata { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; font-size: 0.75rem; }
	dt { color: var(--color-ink-2); }
	dd { overflow-wrap: anywhere; }
	caption { text-align: start; font-weight: 600; padding-block-end: 0.5rem; }
	.probe-record { padding-block: 0.75rem; border-bottom: 1px solid var(--color-line); font-size: 0.75rem; overflow-wrap: anywhere; }
	summary { min-height: 44px; cursor: pointer; padding-block: 0.75rem; }
	summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.inspector :global(button) { min-width: 0; max-width: 100%; min-height: 44px; white-space: normal; overflow-wrap: anywhere; }
	.adjacency { display: grid; gap: 0.375rem; min-width: 0; }
	.adjacency li { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.375rem; min-width: 0; }
	.peer { display: inline-flex; align-items: center; border-radius: 999px; background: transparent; }
	.peer:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.stub { display: inline-flex; align-items: center; gap: 0.25rem; }
	.stub-line { display: inline-block; width: 1.5rem; border-top: 2px dashed var(--color-line-2); }
	/* Same cable vocabulary as the physical-path detail views. */
	.wire { display: inline-block; width: 1.5rem; border-top: 2px solid var(--color-chart-2); }
	.wire-declared, .wire-conflict, .wire-down { border-top-style: dashed; }
	.wire-declared { border-top-color: var(--color-chart-1); }
	.wire-conflict { border-top-color: var(--color-state-warning); }
	.wire-down { border-top-color: var(--color-state-danger); }
	.wire-unknown { border-top: 2px dotted var(--color-line-2); }
</style>
