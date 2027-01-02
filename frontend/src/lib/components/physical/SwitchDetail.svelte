<script lang="ts">
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/physical-ports';
	import { evidenceErrors } from './labels';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { ApiError } from '$lib/api/client';
	import { createDeclaredPortVlan, deleteDeclaredPortVlan, getPhysicalSwitch, updateDeclaredPortVlan } from '$lib/api/physicalPaths';
	import type { DeclaredPortVlanInput, PortVlanEvidence, SwitchDetail, SwitchDetailPort, VlanSource } from '$lib/types/physicalPath';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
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
	import { bitRate, cableTone, isActive, jackState, parseVlanId, speedLabel, vlanCarriage } from './ports';
	import { vlanBadge, vlanShort, vlanSummary } from './vlanText';
	import { switchHref } from './pathModel';

	let { switchId }: { switchId: string } = $props();
	let detail = $state<SwitchDetail | null>(null);
	let error = $state<string | null>(null);
	let loading = $state(true);
	let selectedKey = $state<string | null>(null);
	let generation = 0;
	let vlanFilter = $state('');
	let saving = $state(false);
	let form = $state({ mode: 'access', access: '', native: '', tagged: '', note: '' });
	const filterId = $derived(parseVlanId(vlanFilter));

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
		description: [
			port.cables.length ? t('switch.cabledTo', { peer: port.cables.map((cable) => `${hostName(cable.host_id)} ${cable.host_interface}`).join(', ') }) : port.uplinks.length ? t('switch.uplinkTo', { peer: port.uplinks.map((row) => `${row.peer_switch_name} ${row.peer_port}`).join(', ') }) : null,
			port.vlan ? `${vlanSummary(port.vlan)} (${t(`vlan.source.${port.vlan.source}`)})` : t('vlan.notCollected'),
		].filter(Boolean).join(', '),
		badge: vlanBadge(port.vlan),
		muted: filterId !== null && vlanCarriage(port.vlan, filterId) === null,
	})));
	const selected = $derived(detail?.ports.find((port) => keyOf(port) === selectedKey) ?? null);
	const vlanRows = $derived((detail?.vlans ?? []).filter((row) => filterId === null || row.vlan_id === filterId));
	const vlanRangeRows = $derived((detail?.vlan_ranges ?? []).filter((row) => {
		if (filterId === null) return true;
		const [from, to] = row.range.split('-').map((item) => Number.parseInt(item, 10));
		return from <= filterId && filterId <= to;
	}));
	const snmpVlans = $derived(detail?.vlan_collection?.snmp ?? null);
	const declaredVlan = $derived<PortVlanEvidence | null>(selected?.vlan_evidence?.find((row) => row.basis === 'operator') ?? null);
	const SOURCE_TONE: Record<VlanSource, 'success' | 'info'> = { snmp: 'success', lldp: 'success', declared: 'info' };
	const sourceTone = (row: { source: VlanSource; state: string; conflict: boolean }) => (row.conflict ? 'warning' : row.state === 'stale' ? 'neutral' : SOURCE_TONE[row.source]);
	const observedAt = (seconds: number | null | undefined) => (seconds ? new Date(seconds * 1000).toLocaleString(intlLocale(), { dateStyle: 'short', timeStyle: 'short' }) : null);
	const snmpStatus = $derived.by(() => {
		if (!snmpVlans) return null;
		const at = observedAt(snmpVlans.captured_at);
		if (snmpVlans.state === 'fresh' && at) return t('vlan.snmp.fresh', { at });
		if (snmpVlans.state === 'stale' && at) return t('vlan.snmp.stale', { at });
		if (snmpVlans.state === 'error' || snmpVlans.state === 'unavailable') return t('vlan.snmp.error', { error: snmpVlans.error ?? snmpVlans.state });
		return t(`vlan.snmp.${snmpVlans.state === 'fresh' || snmpVlans.state === 'stale' ? 'unmeasured' : snmpVlans.state}`);
	});
	// The declaration form follows the selected port and starts from its stored declaration, if any.
	$effect(() => {
		const current = declaredVlan;
		void selectedKey;
		untrack(() => {
			form = current
				? { mode: current.mode === 'trunk' ? 'trunk' : 'access', access: current.access_vlan?.toString() ?? '', native: current.native_vlan?.toString() ?? '', tagged: current.tagged_vlans ?? '', note: current.note ?? '' }
				: { mode: 'access', access: '', native: '', tagged: '', note: '' };
		});
	});

	async function saveVlan(event: SubmitEvent) {
		event.preventDefault();
		if (!detail || !selected) return;
		const trunk = form.mode === 'trunk';
		const body: DeclaredPortVlanInput = {
			switch_id: detail.switch.id,
			switch_port: selected.name,
			mode: trunk ? 'trunk' : 'access',
			access_vlan: trunk ? null : parseVlanId(form.access),
			native_vlan: trunk ? parseVlanId(form.native) : null,
			tagged_vlans: trunk ? form.tagged.trim() || null : null,
			note: form.note.trim() || null,
		};
		saving = true;
		try {
			if (declaredVlan?.declared_id) await updateDeclaredPortVlan(declaredVlan.declared_id, body, $auth.token ?? undefined, $auth.projectId ?? undefined);
			else await createDeclaredPortVlan(body, $auth.token ?? undefined, $auth.projectId ?? undefined);
			toast.success(t('vlan.declare.saved'));
			await load();
		} catch (cause) {
			toast.error(t('declared.failed', { error: cause instanceof ApiError ? cause.message : String(cause) }));
		} finally {
			saving = false;
		}
	}

	async function removeVlan() {
		if (!selected || !declaredVlan?.declared_id) return;
		if (!(await confirmDialog(t('vlan.declare.deleteConfirm', { port: selected.name }), { confirmLabel: t('declared.delete') }))) return;
		try {
			await deleteDeclaredPortVlan(declaredVlan.declared_id, $auth.token ?? undefined, $auth.projectId ?? undefined);
			toast.success(t('declared.deleted'));
			await load();
		} catch (cause) {
			toast.error(t('declared.failed', { error: cause instanceof ApiError ? cause.message : String(cause) }));
		}
	}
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
					<h3 class="text-sm font-semibold">{t('vlan.title')}</h3>
					{#if selected.vlan}
						{@const vlan = selected.vlan}
						<dl class="facts" data-testid="port-vlan">
							<div><dt>{t('vlan.modeLabel')}</dt><dd>{vlan.mode ? t(`vlan.mode.${vlan.mode}`) : t('vlan.modeUnknown')}</dd></div>
							{#if vlan.mode === 'access'}<div><dt>{t('vlan.access')}</dt><dd class="font-mono">{vlan.access_vlan ?? '—'}</dd></div>{/if}
							{#if vlan.mode === 'trunk' || vlan.mode === 'hybrid'}<div><dt>{t('vlan.native')}</dt><dd class="font-mono">{vlan.native_vlan ?? t('vlan.notCollected')}</dd></div>{/if}
							<div><dt>PVID</dt><dd class="font-mono">{vlan.pvid ?? t('vlan.notCollected')}</dd></div>
							{#if vlan.tagged_vlans}<div><dt>{t('vlan.tagged')}</dt><dd class="font-mono break-all">{vlan.tagged_vlans}</dd></div>{/if}
							{#if vlan.untagged_vlans && vlan.mode !== 'access'}<div><dt>{t('vlan.untagged')}</dt><dd class="font-mono break-all">{vlan.untagged_vlans}</dd></div>{/if}
							{#if vlan.member_vlans}<div><dt>{t('vlan.member')}</dt><dd class="font-mono break-all">{vlan.member_vlans}</dd></div>{/if}
						</dl>
						{#if vlan.conflict}<Alert tone="warning">{t('vlan.conflict')}</Alert>{/if}
						<ul class="grid gap-1" aria-label={t('vlan.evidence')}>
							{#each selected.vlan_evidence ?? [] as row, index (index)}
								<li class="flex flex-wrap items-center gap-2 text-xs">
									<Pill tone={sourceTone(row)} size="xs">{t(`vlan.basis.${row.basis}`)}</Pill>
									<span>{vlanSummary(row)}</span>
									{#if row.state === 'stale'}<span class="text-ink-2">{t('vlan.stale')}</span>{/if}
									{#if row.conflict}<span class="text-ink-2">{t('vlan.conflictShort')}</span>{/if}
									{#if row.truncated}<span class="text-ink-2">{t('vlan.truncated')}</span>{/if}
									{#if observedAt(row.captured_at)}<span class="text-ink-2">{observedAt(row.captured_at)}</span>{/if}
									{#if row.note}<span class="text-ink-2">{row.note}</span>{/if}
								</li>
							{/each}
						</ul>
					{:else}
						<p class="text-xs text-ink-2" data-testid="port-vlan-none">{t('vlan.notCollectedHelp')}</p>
					{/if}
					<details class="declare">
						<summary>{declaredVlan ? t('vlan.declare.edit') : t('vlan.declare.title')}</summary>
						<p class="text-xs text-ink-2">{t('vlan.declare.help')}</p>
						<form class="grid gap-3 sm:grid-cols-2" onsubmit={saveVlan}>
							<Field label={t('vlan.modeLabel')} for="vlan-mode">
								<SelectInput id="vlan-mode" bind:value={form.mode}>
									<option value="access">{t('vlan.mode.access')}</option>
									<option value="trunk">{t('vlan.mode.trunk')}</option>
								</SelectInput>
							</Field>
							{#if form.mode === 'trunk'}
								<Field label={t('vlan.declare.native')} for="vlan-native"><TextInput id="vlan-native" bind:value={form.native} inputmode="numeric" maxlength={4} pattern={'[0-9]{1,4}'} placeholder="1" /></Field>
								<Field label={t('vlan.tagged')} for="vlan-tagged" help={t('vlan.declare.taggedHelp')} required class="sm:col-span-2"><TextInput id="vlan-tagged" bind:value={form.tagged} required maxlength={2048} placeholder="100,200-210" /></Field>
							{:else}
								<Field label={t('vlan.access')} for="vlan-access" required><TextInput id="vlan-access" bind:value={form.access} required inputmode="numeric" maxlength={4} pattern={'[0-9]{1,4}'} placeholder="20" /></Field>
							{/if}
							<Field label={t('declared.note')} for="vlan-note" class="sm:col-span-2"><TextInput id="vlan-note" bind:value={form.note} maxlength={255} /></Field>
							<div class="flex flex-wrap gap-2 sm:col-span-2">
								<Button type="submit" size="sm" disabled={saving} ariaBusy={saving}>{t('vlan.declare.submit')}</Button>
								{#if declaredVlan}<Button variant="ghost" size="sm" onclick={removeVlan} disabled={saving}>{t('vlan.declare.delete')}</Button>{/if}
							</div>
						</form>
					</details>
					<h3 class="text-sm font-semibold">{t('switch.cables')}</h3>
					<ul class="grid gap-2">
						{#each selected.cables as cable (cable.id)}
							{@const tone = cableTone(cable.evidence, cable.state, cable.conflict)}
							<li class="flex flex-wrap items-center gap-2">
								<PortPill label={selected.name} speedMbps={selected.speed_mbps} state={selected.operstate} vlan={vlanShort(selected.vlan)} />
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
									<PortPill label={uplink.port} speedMbps={selected.speed_mbps} state={selected.operstate} vlan={vlanShort(selected.vlan)} />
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
				<p class="text-xs text-ink-2">{t('vlan.tableHelp')}</p>
				{#if snmpStatus}<p class="text-xs text-ink-2" data-testid="vlan-snmp-status">{snmpStatus}</p>{/if}
				{#if detail.vlan_collection}<p class="text-xs text-ink-2">{t('vlan.coverage', { known: String(detail.vlan_collection.ports_with_evidence), total: String(detail.vlan_collection.ports_total) })}</p>{/if}
				<Field label={t('vlan.filter')} for="vlan-filter" help={vlanFilter.trim() && filterId === null ? t('vlan.filterInvalid') : undefined}>
					<TextInput id="vlan-filter" type="search" bind:value={vlanFilter} inputmode="numeric" maxlength={4} placeholder="20" />
				</Field>
				<ul class="grid gap-2" aria-label={t('switch.vlans')}>
					{#each vlanRows as vlan (vlan.vlan_id)}
						<li class="vlan-row">
							<span class="font-mono font-semibold">{vlan.vlan_id}</span>
							{#if vlan.name}<span class="text-xs text-ink-2">{vlan.name}</span>{/if}
							{#each vlan.members as group (`${group.tagging}:${group.source}`)}
								<span class="members"><Pill tone={group.source === 'declared' ? 'info' : 'success'} size="xs">{t(`vlan.tagging.${group.tagging}`)} · {t(`vlan.source.${group.source}`)}</Pill><span class="text-xs font-mono">{group.ports.join(', ')}</span></span>
							{/each}
						</li>
					{/each}
					{#each vlanRangeRows as group (`${group.range}:${group.tagging}:${group.source}`)}
						<li class="vlan-row">
							<span class="font-mono font-semibold">{group.range}</span>
							<span class="members"><Pill tone="info" size="xs">{t(`vlan.tagging.${group.tagging}`)} · {t(`vlan.source.${group.source}`)}</Pill><span class="text-xs font-mono">{group.ports.join(', ')}</span></span>
						</li>
					{/each}
					{#if !vlanRows.length && !vlanRangeRows.length}
						<li class="text-xs text-ink-2">{filterId === null ? t('vlan.noneCollected') : t('vlan.filterEmpty', { vlan: String(filterId) })}</li>
					{/if}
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
	.vlan-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.5rem; font-size: 0.875rem; }
	.members { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 0.25rem; min-width: 0; }
	.declare { border-top: 1px solid var(--color-line); padding-top: 0.5rem; display: grid; gap: 0.5rem; }
	.declare summary { cursor: pointer; font-size: 0.8125rem; font-weight: 600; color: var(--color-ink-1); }
	.declare summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.declare[open] summary { margin-bottom: 0.5rem; }
	.peer { border-radius: 999px; }
	.peer:focus-visible { outline: none; box-shadow: var(--focus-ring); }
</style>
