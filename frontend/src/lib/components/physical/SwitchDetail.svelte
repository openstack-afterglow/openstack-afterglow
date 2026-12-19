<script lang="ts">
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/physical-ports';
	import { evidenceErrors } from './labels';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { ApiError } from '$lib/api/client';
	import { getPhysicalSwitch } from '$lib/api/physicalPaths';
	import type { SwitchDetail, SwitchDetailPort } from '$lib/types/physicalPath';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import DeviceChassis from './DeviceChassis.svelte';
	import PortStrip, { type StripPort } from './PortStrip.svelte';
	import PortPill from './PortPill.svelte';
	import PortLegend from './PortLegend.svelte';
	import { bitRate, cableTone, isActive, jackState, speedLabel, vlanRanges } from './ports';
	import { switchHref } from './pathModel';

	let { switchId }: { switchId: string } = $props();
	let detail = $state<SwitchDetail | null>(null);
	let error = $state<string | null>(null);
	let loading = $state(true);
	let selectedKey = $state<string | null>(null);
	let generation = 0;

	async function load() {
		const current = ++generation;
		loading = true;
		try {
			const next = await getPhysicalSwitch(switchId, $auth.token ?? undefined, $auth.projectId ?? undefined);
			if (current !== generation) return;
			detail = next;
			error = null;
			if (!next.ports.some((port) => keyOf(port) === selectedKey)) selectedKey = next.ports.find((port) => port.cables.length || port.uplinks.length) ? keyOf(next.ports.find((port) => port.cables.length || port.uplinks.length)!) : null;
		} catch (cause) {
			if (current !== generation) return;
			error = cause instanceof ApiError && cause.status === 404 ? t('switch.notFound') : t('switches.loadFailed');
		} finally {
			if (current === generation) loading = false;
		}
	}
	$effect(() => { void switchId; untrack(load); });

	const keyOf = (port: SwitchDetailPort) => port.id ?? `name:${port.name}`;
	const hostName = (id: string) => detail?.hosts.find((host) => host.id === id)?.name ?? id;
	const strip = $derived<StripPort[]>((detail?.ports ?? []).map((port) => ({
		key: keyOf(port),
		name: port.name,
		speedMbps: port.speed_mbps,
		state: port.operstate ?? 'unknown',
		active: isActive(port.rx_bytes_per_second, port.tx_bytes_per_second),
		description: port.cables.length ? t('switch.cabledTo', { peer: port.cables.map((cable) => `${hostName(cable.host_id)} ${cable.host_interface}`).join(', ') }) : port.uplinks.length ? t('switch.uplinkTo', { peer: port.uplinks.map((row) => `${row.peer_switch_name} ${row.peer_port}`).join(', ') }) : undefined,
	})));
	const selected = $derived(detail?.ports.find((port) => keyOf(port) === selectedKey) ?? null);
	const vlans = $derived.by(() => {
		const rows = new Map<string, { range: string; ports: Set<string>; physnet: string | null }>();
		for (const port of detail?.ports ?? []) for (const cable of port.cables) for (const range of vlanRanges(cable.vlans)) {
			const key = range.from === range.to ? String(range.from) : `${range.from}-${range.to}`;
			const row = rows.get(key) ?? { range: key, ports: new Set<string>(), physnet: cable.physical_network };
			row.ports.add(port.name);
			rows.set(key, row);
		}
		return [...rows.values()].sort((a, b) => Number.parseInt(a.range, 10) - Number.parseInt(b.range, 10));
	});
	const counts = $derived.by(() => {
		const ports = detail?.ports ?? [];
		return { up: ports.filter((port) => jackState(port.operstate) === 'up').length, down: ports.filter((port) => jackState(port.operstate) === 'down').length, total: ports.length };
	});
	function workloads(hostId: string) {
		const rows = detail?.attachments[hostId] ?? [];
		return {
			instances: new Set(rows.filter((row) => row.device_owner.startsWith('compute:')).map((row) => row.device_id)).size,
			routers: rows.filter((row) => row.device_owner.startsWith('network:router')).length,
			dhcp: rows.filter((row) => row.device_owner === 'network:dhcp').length,
		};
	}
	const TONE = { verified: 'success', declared: 'info', conflict: 'warning', down: 'danger', unknown: 'neutral' } as const;
</script>

<PageShell>
	<PageHeader breadcrumb={t('switch.breadcrumb')} title={detail?.switch.name ?? t('switch.title')} subtitle={detail?.switch.chassis_id ? `${t('switch.chassis')} ${detail.switch.chassis_id}` : undefined}>
		{#snippet actions()}
			<Button variant="ghost" href="/admin/infrastructure-topology/switches">{t('switch.back')}</Button>
			<Button variant="secondary" onclick={load} disabled={loading}>{t('section.refresh')}</Button>
		{/snippet}
	</PageHeader>
	{#if loading && !detail}
		<LoadingState variant="surface" label={t('switches.loading')} />
	{:else if error}
		<Alert tone="danger">{error}</Alert>
	{:else if detail}
		{#if detail.errors.length}<Alert tone="warning">{t('section.partial', { errors: evidenceErrors(detail.errors) })}</Alert>{/if}
		<DeviceChassis kind="switch" title={detail.switch.name} subtitle={t('switches.portsUp', { up: String(counts.up), total: String(counts.total) })} status={{ label: t(`source.${detail.switch.source}`), tone: detail.switch.source === 'declared' ? 'info' : detail.switch.state === 'fresh' ? 'success' : 'neutral' }}>
			<p class="text-xs font-semibold text-ink-2">{t('switch.ports')}</p>
			{#if strip.length}
				<PortStrip ports={strip} layout="rack" ariaLabel={t('switch.portsAria', { name: detail.switch.name })} selected={selectedKey} onselect={(port) => { selectedKey = port.key; }} />
			{:else}
				<p class="text-xs text-ink-2">{t('switch.noPorts')}</p>
			{/if}
			<PortLegend cables={false} />
		</DeviceChassis>

		<div class="mt-4 grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
			<section class="panel" aria-labelledby="port-detail-title" aria-live="polite">
				<h2 id="port-detail-title" class="text-base font-semibold">{t('switch.portDetail')}{#if selected} · <span class="font-mono">{selected.name}</span>{/if}</h2>
				{#if selected}
					<dl class="facts">
						<div><dt>{t('switch.operstate')}</dt><dd>{t(`state.${jackState(selected.operstate)}`)}</dd></div>
						<div><dt>{t('switch.speed')}</dt><dd>{speedLabel(selected.speed_mbps) ?? t('speedUnknown')}</dd></div>
						<div><dt>{t('switch.alias')}</dt><dd class="break-all">{selected.alias ?? '—'}</dd></div>
						<div><dt>ifIndex</dt><dd>{selected.ifindex?.toLocaleString(intlLocale()) ?? '—'}</dd></div>
						<div><dt>{t('switch.rx')}</dt><dd>{bitRate(selected.rx_bytes_per_second) ?? t('unknown')}</dd></div>
						<div><dt>{t('switch.tx')}</dt><dd>{bitRate(selected.tx_bytes_per_second) ?? t('unknown')}</dd></div>
					</dl>
					<h3 class="text-sm font-semibold">{t('switch.cables')}</h3>
					<ul class="grid gap-2">
						{#each selected.cables as cable (cable.id)}
							{@const tone = cableTone(cable.evidence, cable.state, cable.conflict)}
							<li class="flex flex-wrap items-center gap-2">
								<PortPill label={selected.name} speedMbps={selected.speed_mbps} state={selected.operstate} />
								<span class="wire wire-{tone}" aria-hidden="true"></span>
								<PortPill owner={hostName(cable.host_id)} label={cable.host_interface} speedMbps={detail.hosts.find((host) => host.id === cable.host_id)?.nics.find((nic) => nic.name === cable.host_interface)?.speed_mbps} state={detail.hosts.find((host) => host.id === cable.host_id)?.nics.find((nic) => nic.name === cable.host_interface)?.operstate} />
								<Pill tone={TONE[tone]} size="xs">{t(`cable.${tone}`)}</Pill>
								{#if cable.vlans}<span class="text-xs text-ink-2">VLAN {cable.vlans}</span>{/if}
							</li>
						{:else}
							<li class="text-xs text-ink-2">{t('switch.noCable')}</li>
						{/each}
					</ul>
					{#if selected.uplinks.length}
						<h3 class="text-sm font-semibold">{t('switch.uplinks')}</h3>
						<ul class="grid gap-2">
							{#each selected.uplinks as uplink (uplink.id)}
								<li class="flex flex-wrap items-center gap-2">
									<PortPill label={uplink.port} speedMbps={selected.speed_mbps} state={selected.operstate} />
									<span class="wire wire-verified" aria-hidden="true"></span>
									{#if switchHref(uplink.peer_switch_id)}<a class="peer" href={switchHref(uplink.peer_switch_id)}><PortPill owner={uplink.peer_switch_name} label={uplink.peer_port} /></a>{:else}<PortPill owner={uplink.peer_switch_name} label={uplink.peer_port} />{/if}
									<Pill tone="success" size="xs">{t('cable.verified')}</Pill>
								</li>
							{/each}
						</ul>
					{/if}
				{:else}
					<p class="text-sm text-ink-2">{t('switch.selectPort')}</p>
				{/if}
			</section>

			<section class="panel" aria-labelledby="vlan-title">
				<h2 id="vlan-title" class="text-base font-semibold">{t('switch.vlans')}</h2>
				<p class="text-xs text-ink-2">{t('switch.vlanDeclaredOnly')}</p>
				<ul class="grid gap-1">
					{#each vlans as vlan (vlan.range)}
						<li class="flex flex-wrap items-center gap-2 text-sm"><span class="font-mono font-semibold">{vlan.range}</span>{#if vlan.physnet}<span class="text-xs text-ink-2">{vlan.physnet}</span>{/if}<span class="text-xs text-ink-2 font-mono">{[...vlan.ports].join(', ')}</span></li>
					{:else}
						<li class="text-xs text-ink-2">{t('switch.noVlans')}</li>
					{/each}
				</ul>
			</section>
		</div>

		<section class="mt-4 grid gap-3" aria-labelledby="hosts-title">
			<h2 id="hosts-title" class="text-base font-semibold">{t('switch.hosts')}</h2>
			<div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
				{#each detail.hosts as host (host.id)}
					{@const work = workloads(host.id)}
					<DeviceChassis kind="host" title={host.name} subtitle={host.role} status={host.observation_state === 'fresh' ? { label: t('observed.fresh'), tone: 'success' } : { label: t('observed.unmeasured'), tone: 'neutral' }}>
						<div class="flex flex-wrap gap-1">
							{#each detail.ports.flatMap((port) => port.cables.filter((cable) => cable.host_id === host.id).map((cable) => ({ port, cable }))) as row (row.cable.id)}
								<PortPill label={`${row.cable.host_interface} → ${row.port.name}`} speedMbps={row.port.speed_mbps} state={row.port.operstate} />
							{/each}
						</div>
						<p class="text-xs text-ink-2">{t('switch.instances', { count: String(work.instances) })} · {t('switch.routers', { count: String(work.routers) })} · {t('switch.dhcp', { count: String(work.dhcp) })}</p>
					</DeviceChassis>
				{:else}
					<p class="text-sm text-ink-2">{t('switch.noHosts')}</p>
				{/each}
			</div>
		</section>
	{/if}
</PageShell>

<style>
	.panel { display: grid; gap: 0.625rem; align-content: start; min-width: 0; padding: 1rem; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface-base); }
	.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(8rem, 1fr)); gap: 0.5rem 1rem; font-size: 0.8125rem; }
	.facts dt { color: var(--color-ink-2); font-size: 0.75rem; }
	.wire { display: inline-block; width: 1.75rem; border-top: 2px solid var(--color-chart-2); }
	.wire-declared { border-top: 2px dashed var(--color-chart-1); }
	.wire-conflict { border-top: 2px dashed var(--color-state-warning); }
	.wire-down { border-top: 2px dashed var(--color-state-danger); }
	.wire-unknown { border-top: 2px dotted var(--color-line-2); }
	.peer { border-radius: 999px; }
	.peer:focus-visible { outline: none; box-shadow: var(--focus-ring); }
</style>
