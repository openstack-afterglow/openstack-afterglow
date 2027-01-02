<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { t } from '$lib/i18n/ns/physical-ports';
	import Pill from '$lib/components/ui/Pill.svelte';
	import type { DesignTone } from '$lib/design/tokens';
	import type { PhysicalPath } from '$lib/types/physicalPath';
	import CableLink from './CableLink.svelte';
	import DeviceChassis from './DeviceChassis.svelte';
	import PortJack from './PortJack.svelte';
	import PortPill from './PortPill.svelte';
	import { vlanShort } from './vlanText';
	import { buildPathModel, segmentLabel, switchHref, vnicAnchor, type CableRow } from './pathModel';
	import { isActive, orthogonalPath, speedLabel, verticalPath, type CableTone } from './ports';

	let { path }: { path: PhysicalPath } = $props();
	const model = $derived(buildPathModel(path));
	let root = $state<HTMLElement>();
	let width = $state(0);
	let drawn = $state<{ id: string; d: string; tone: CableTone | 'virtual'; title: string; animated: boolean }[]>([]);
	const stacked = $derived(width > 0 && width < 760);

	const TONE: Record<CableTone, DesignTone> = { verified: 'success', declared: 'info', conflict: 'warning', down: 'danger', unknown: 'neutral' };
	function evidenceLabel(row: CableRow) {
		return row.cable.conflict ? t('cable.conflict') : t(`cable.${row.tone}`);
	}
	function hostNic(row: CableRow) {
		const host = model.hosts.find((item) => item.host.id === row.cable.host_id);
		return { name: host?.host.name ?? row.cable.host_id, nic: host?.nics.find((item) => item.nic.name === row.cable.host_interface)?.nic };
	}

	function measure() {
		if (!root) return;
		const box = root.getBoundingClientRect();
		const anchors = new Map<string, DOMRect>();
		for (const element of root.querySelectorAll<HTMLElement>('[data-port-anchor]')) anchors.set(element.dataset.portAnchor!, element.getBoundingClientRect());
		drawn = model.segments.flatMap((segment) => {
			const a = anchors.get(segment.from), b = anchors.get(segment.to);
			if (!a || !b || (a.width === 0 && b.width === 0)) return [];
			const d = stacked
				? verticalPath(a.left + a.width / 2 - box.left, a.bottom - box.top, b.left + b.width / 2 - box.left, b.top - box.top)
				: orthogonalPath(a.right - box.left, a.top + a.height / 2 - box.top, b.left - box.left, b.top + b.height / 2 - box.top);
			return [{ id: segment.id, d, tone: segment.tone, title: segment.title, animated: segment.animated }];
		});
	}

	onMount(() => {
		if (typeof ResizeObserver === 'undefined') return;
		const observer = new ResizeObserver(() => measure());
		if (root) observer.observe(root);
		return () => observer.disconnect();
	});
	$effect(() => {
		void model; void stacked;
		tick().then(measure);
	});
</script>

<div class="path-view" class:stacked bind:this={root} bind:clientWidth={width} data-testid="physical-path-view">
	<svg class="cables" aria-hidden="true">
		{#each drawn as cable (cable.id)}<CableLink id={cable.id} d={cable.d} tone={cable.tone} title={cable.title} animated={cable.animated} />{/each}
	</svg>

	<div class="col" aria-label={path.subject.kind === 'network' ? t('column.carriage') : t('column.vnic')} role="group">
		<p class="col-title">{path.subject.kind === 'network' ? t('column.carriage') : t('column.vnic')}</p>
		{#if path.subject.kind === 'network'}
			{#each model.hosts as row (row.host.id)}
				<div class="card vnic" data-port-anchor={row.anchor}>
					<p class="font-mono text-xs break-all">{row.host.name}</p>
					<p class="text-xs text-ink-2">{t('carriage.ports', { count: String(row.carriagePorts ?? row.vnics.length) })}</p>
				</div>
			{/each}
		{:else}
			{#each model.hosts.flatMap((row) => row.vnics) as vnic (vnic.port_id)}
				<div class="card vnic" data-port-anchor={vnicAnchor(vnic.port_id)}>
					<p class="font-mono text-xs break-all">{vnic.name || vnic.port_id.slice(0, 8)}{vnic.device_owner?.startsWith('network:router') ? ` · ${t('vnic.routerPort')}` : ''}</p>
					<p class="text-xs break-all"><span class="text-ink-2">{t('vnic.network')}</span> {vnic.network.name ?? vnic.network.id.slice(0, 8)} · <span class="font-mono">{segmentLabel(vnic)}</span></p>
					{#if vnic.ips.length}<p class="font-mono text-xs break-all">{vnic.ips.join(', ')}</p>{/if}
					{#if vnic.mac}<p class="font-mono text-xs text-ink-2">{vnic.mac}</p>{/if}
					<p class="chain font-mono text-xs" aria-label={t('vnic.chain')}>{[vnic.tap, vnic.integration_bridge, vnic.provider_bridge].filter(Boolean).join(' → ') || vnic.vif_type || t('unknown')}</p>
				</div>
			{/each}
		{/if}
		{#each model.unplaced as vnic (vnic.port_id)}
			<div class="card vnic unplaced">
				<p class="font-mono text-xs break-all">{vnic.name || vnic.port_id.slice(0, 8)}</p>
				<p class="text-xs text-ink-2">{vnic.binding_host ? t('vnic.unobserved', { host: vnic.binding_host }) : t('vnic.unbound')}</p>
			</div>
		{/each}
	</div>

	<div class="col" role="group" aria-label={t('column.host')}>
		<p class="col-title">{t('column.host')}</p>
		{#each model.hosts as row (row.host.id)}
			<DeviceChassis kind="host" title={row.host.name} subtitle={[row.host.role, row.host.agent?.type].filter(Boolean).join(' · ')} status={row.host.observation_state === 'fresh' ? { label: t('observed.fresh'), tone: 'success' } : { label: t(`observed.${row.host.observation_state === 'stale' ? 'stale' : 'unmeasured'}`), tone: 'neutral' }}>
				{#if row.bridges.length}<p class="text-xs"><span class="text-ink-2">{t('host.virtual')}</span> <span class="font-mono">{row.bridges.join(' · ')}</span></p>{/if}
				{#if row.host.agent && row.host.agent.alive === false}<p class="text-xs warn">{t('host.agentDown')}</p>{/if}
				<ul class="nics" aria-label={t('host.nics')}>
					{#each row.nics as nic (nic.anchor)}
						<li class="nic">
							<PortJack name={nic.nic.name} speedMbps={nic.nic.speed_mbps} state={nic.nic.operstate} active={isActive(nic.nic.rx_bytes_per_second, nic.nic.tx_bytes_per_second)} anchor={nic.anchor} size="sm" description={nic.carries ? t('nic.carries', { basis: t(`basis.${nic.carries}`) }) : undefined} />
							<div class="nic-text">
								<p class="font-mono text-xs">{nic.nic.name} <span class="text-ink-2">{speedLabel(nic.nic.speed_mbps) ?? t('speedUnknownShort')}{nic.nic.mtu ? ` · MTU ${nic.nic.mtu}` : ''}{nic.nic.master && nic.nic.master !== 'ovs-system' ? ` · ${nic.nic.master}` : nic.nic.master === 'ovs-system' ? ' · OVS' : ''}</span></p>
								{#if nic.carries}<Pill tone={nic.carries === 'unverified' || nic.carries === 'ovs_member' ? 'neutral' : 'accent'} size="xs">{t(`basis.${nic.carries}`)}</Pill>{/if}
								{#each nic.cables as cable (cable.cable.id)}<Pill tone={TONE[cable.tone]} size="xs">{evidenceLabel(cable)}</Pill>{/each}
								{#if !nic.cables.length}<span class="stub" aria-label={t('cable.unknown')}><span class="stub-line" aria-hidden="true"></span><span class="text-xs text-ink-2">? {t('cable.unknown')}</span></span>{/if}
							</div>
						</li>
					{:else}
						<li class="text-xs text-ink-2">{t('host.noNics')}</li>
					{/each}
				</ul>
			</DeviceChassis>
		{:else}
			<p class="text-xs text-ink-2">{t('host.none')}</p>
		{/each}
	</div>

	<div class="col" role="group" aria-label={t('column.switch')}>
		<p class="col-title">{t('column.switch')}</p>
		{#each model.switches as item (item.id)}
			<DeviceChassis kind="switch" title={item.name} subtitle={item.declared ? t('switch.declared') : null} href={switchHref(item.id)} hrefLabel={t('switch.open')} status={item.declared ? { label: t('source.declared'), tone: 'info' } : { label: t(`observed.${item.state === 'fresh' ? 'fresh' : item.state === 'stale' ? 'stale' : 'unmeasured'}`), tone: item.state === 'fresh' ? 'success' : 'neutral' }}>
				<ul class="nics">
					{#each item.ports as row (row.anchor)}
						<li class="nic">
							<PortJack name={row.port.name} speedMbps={row.port.speed_mbps} state={row.port.operstate ?? 'unknown'} active={isActive(row.port.rx_bytes_per_second, row.port.tx_bytes_per_second)} anchor={row.anchor} size="sm" />
							<PortPill label={row.port.name} speedMbps={row.port.speed_mbps} state={row.port.operstate ?? 'unknown'} vlan={vlanShort(row.port.vlan)} />
						</li>
					{/each}
				</ul>
			</DeviceChassis>
		{:else}
			<p class="text-xs text-ink-2">{t('switch.noneEvidenced')}</p>
		{/each}
	</div>
</div>

<div class="mt-3">
	<p class="text-sm font-semibold">{t('cables.title')}</p>
	<ul class="cable-list" aria-label={t('cables.title')}>
		{#each model.cables as row (row.cable.id)}
			{@const end = hostNic(row)}
			<li class="cable-row">
				<PortPill owner={end.name} label={row.cable.host_interface} speedMbps={end.nic?.speed_mbps} state={end.nic?.operstate} />
				<span aria-hidden="true" class="wire wire-{row.tone}"></span>
				<PortPill owner={row.switchName} label={row.cable.switch_port} speedMbps={row.port?.speed_mbps} state={row.port?.operstate ?? 'unknown'} vlan={vlanShort(row.port?.vlan)} />
				<Pill tone={TONE[row.tone]} size="xs">{evidenceLabel(row)}</Pill>
				{#if row.cable.vlans}<span class="text-xs text-ink-2">VLAN {row.cable.vlans}</span>{/if}
			</li>
		{:else}
			<li class="text-xs text-ink-2">{t('cables.none')}</li>
		{/each}
	</ul>
</div>

<style>
	.path-view { position: relative; display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr) minmax(0, 1.1fr); gap: 1rem 2.75rem; align-items: start; min-width: 0; }
	.path-view.stacked { grid-template-columns: minmax(0, 1fr); gap: 1.75rem; }
	.cables { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; z-index: 1; }
	.col { display: grid; gap: 0.625rem; min-width: 0; position: relative; z-index: 2; }
	.col-title { font-size: 0.75rem; font-weight: 600; color: var(--color-ink-2); text-transform: uppercase; letter-spacing: 0.04em; }
	.card { border: 1px dashed var(--color-line-2); border-radius: var(--radius-md); background: var(--color-surface-raised); padding: 0.5rem 0.625rem; display: grid; gap: 0.125rem; min-width: 0; }
	.unplaced { opacity: 0.8; }
	.chain { color: var(--color-ink-2); overflow-wrap: anywhere; }
	.nics { display: grid; gap: 0.375rem; }
	.nic { display: flex; align-items: center; gap: 0.5rem; min-width: 0; }
	.nic-text { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.375rem; min-width: 0; }
	.stub { display: inline-flex; align-items: center; gap: 0.25rem; }
	.stub-line { display: inline-block; width: 1.5rem; border-top: 2px dashed var(--color-line-2); }
	.warn { color: var(--color-state-warning-text); }
	.cable-list { display: grid; gap: 0.375rem; margin-top: 0.375rem; }
	.cable-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem; min-width: 0; }
	.wire { display: inline-block; width: 1.75rem; border-top: 2px solid var(--color-chart-2); }
	.wire-declared, .wire-conflict, .wire-down { border-top-style: dashed; }
	.wire-declared { border-top-color: var(--color-chart-1); }
	.wire-conflict { border-top-color: var(--color-state-warning); }
	.wire-down { border-top-color: var(--color-state-danger); }
	.wire-unknown { border-top: 2px dotted var(--color-line-2); }
</style>
