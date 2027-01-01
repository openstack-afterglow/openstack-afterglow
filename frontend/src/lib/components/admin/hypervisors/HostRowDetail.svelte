<script lang="ts">
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import { formatNumber, formatStorage } from '$lib/utils/format';
	import type { HostMetricKey, HostObservationStatus } from '$lib/types/hostHealth';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import HostMetricCell from './HostMetricCell.svelte';
	import HostSensorDetail from './HostSensorDetail.svelte';
	import { observationTime } from './observationTime';
	import { allocated, gpuFor, sendsHeartbeat, type HostRow, type HostSources } from './hostInventory';

	/** Everything the two former tables knew about one host, shared by the opened row and the phone card. */
	let { row, sources, onSelect }: { row: HostRow; sources: HostSources; onSelect: (id: string) => void } = $props();

	const metricKeys: HostMetricKey[] = ['cpu', 'memory', 'disk', 'network_rx', 'network_tx'];
	const allocation = $derived(row.allocation);
	const gpu = $derived(allocation ? gpuFor(allocation, sources.gpu) : null);
	const vcpu = $derived(allocation ? allocated(allocation.vcpus_used, allocation.vcpus_allowed, allocation.vcpus) : null);
	const ram = $derived(allocation ? allocated(allocation.memory_used_mb, allocation.memory_allowed_mb, allocation.memory_size_mb) : null);
	const disk = $derived(allocation ? allocated(allocation.local_disk_used_gb, allocation.local_disk_gb, null) : null);
	const gib = (mb: number) => formatNumber(Math.round(mb / 1024));
	const tone = (status: HostObservationStatus) => status === 'up' ? 'success' : status === 'down' ? 'danger' : 'neutral';
	const gpuText = $derived(!gpu ? '' : gpu.state === 'loading' ? t('hostTable.pendingAllocation')
		: gpu.state === 'failed' || gpu.state === 'unread' ? t('hostTable.sourceState.failed')
		: gpu.state === 'none' ? t('hostTable.noGpu')
		: gpu.host!.gpu_groups.map((group) => `${group.device_name} ${formatNumber(group.used)}/${formatNumber(group.total)}`).join(', '));
</script>

<div class="space-y-4 text-xs text-ink-2">
	{#if row.gap}<Alert tone="warning" title={t(`hostTable.gap.${row.gap}`)}>{t(`hostTable.gapHelp.${row.gap}`)}</Alert>{/if}
	<div class="grid gap-x-8 gap-y-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.6fr)]">
		<section class="min-w-0 space-y-2">
			<h3 class="font-medium text-ink-0">{t('hostTable.section.allocation')}</h3>
			{#if allocation}
				{#if sources.allocation !== 'current'}<p class="text-state-warning-text">{t('hostTable.allocationKept')}</p>{/if}
				<dl class="host-facts">
					<dt>{t('hostHealth.host')}</dt><dd class="font-mono">{allocation.name}</dd>
					<dt>ID</dt><dd class="font-mono">{allocation.id}</dd>
					<dt>{t('hostTable.serviceHost')}</dt><dd class="font-mono">{allocation.service_host ?? '—'}</dd>
					<dt>{t('hostTable.address')}</dt><dd class="font-mono">{allocation.host_ip ?? '—'}</dd>
					<dt>{t('hostTable.column.vms')}</dt><dd>{formatNumber(allocation.running_vms)}</dd>
					<dt>{t('hostTable.column.vcpu')}</dt><dd>{vcpu ? `${formatNumber(vcpu.used)} / ${formatNumber(vcpu.total)}` : t('hostTable.notReported')}</dd>
					<dt>{t('hostTable.column.ram')}</dt><dd>{ram ? `${gib(ram.used)} / ${gib(ram.total)} GiB` : t('hostTable.notReported')}</dd>
					<dt>{t('hostTable.localDisk')}</dt><dd>{disk ? `${formatStorage(disk.used)} / ${formatStorage(disk.total)}` : t('hostTable.notReported')}</dd>
					<dt>{t('hostTable.column.gpu')}</dt><dd>{gpuText}</dd>
					<dt>{t('hypervisors.cpuModel')}</dt><dd>{allocation.cpu_model ?? '—'}</dd>
				</dl>
				<Button variant="secondary" size="sm" onclick={() => onSelect(allocation.id)}>{t('hostTable.openHost')}</Button>
			{:else if sources.allocation === 'loading'}<p>{t('hostTable.pendingAllocation')}</p>
			{:else if !sources.allocationKnown}<p>{t('hostTable.sourceState.failed')}</p>
			{:else if !row.roles.includes('compute')}<p>{t('hostTable.notApplicable')}</p>
			{:else}<p>{t('hostTable.gap.notAllocated')}</p>{/if}
		</section>
		<section class="min-w-0 space-y-3">
			<h3 class="font-medium text-ink-0">{t('hostHealth.probe')} · {t('hostHealth.service')}</h3>
			{#each row.observations as host (host.id)}
				{@const reach = sources.verified ? host.reachability.status : 'unknown'}
				{@const beat = sources.verified ? host.heartbeat.status : 'unknown'}
				<div class="space-y-1">
					<p class="text-ink-1">{t(`hostHealth.role.${host.role}`)} · <span class="break-all font-mono">{host.address ?? '—'}</span></p>
					<div class="host-signal"><span>{t('hostHealth.probe')}</span><Pill dot tone={tone(reach)}>{t(`hostHealth.connection.${reach}`)}</Pill></div>
					<p class="tabular-nums">{observationTime(host.reachability.checked_at)}{#if sources.verified && host.reachability.latency_ms !== null} · {t('hostHealth.latency', { value: host.reachability.latency_ms.toLocaleString(intlLocale(), { maximumFractionDigits: 1 }) })}{/if}</p>
					{#if host.reachability.error}<p class="break-words"><code>{host.reachability.error}</code></p>{/if}
					<div class="host-signal"><span>{t('hostHealth.service')}</span><Pill dot tone={tone(beat)}>{t(sendsHeartbeat(host) ? `hostHealth.heartbeat.${beat}` : 'hostTable.notReported')}</Pill></div>
					<p class="break-words tabular-nums">{#if host.heartbeat.source}{host.heartbeat.source} · {/if}{observationTime(host.heartbeat.updated_at)}</p>
				</div>
			{:else}<p>{sources.observation === 'loading' ? t('hostTable.pendingObservation') : t(sources.observation === 'current' ? 'hostTable.gap.notObserved' : `hostTable.sourceState.${sources.observation}`)}</p>{/each}
		</section>
		<section class="min-w-0 space-y-2">
			<h3 class="font-medium text-ink-0">{t('hostTable.section.observation')}</h3>
			{#if row.observation}
				{@const measured = row.observation}
				<div class="grid grid-cols-[repeat(auto-fit,minmax(8rem,1fr))] gap-x-4 gap-y-3">
					{#each metricKeys as key (key)}
						<div class="min-w-0"><p>{t(`hostHealth.metric.${key}`)}</p><HostMetricCell metric={measured.metrics[key]} verified={sources.verified && measured.reachability.status === 'up'} label={t(`hostHealth.metric.${key}`)} /></div>
					{/each}
				</div>
				{#if measured.metrics_error}<p class="break-words text-state-warning-text">{t('hostHealth.metricsFailed')} <code>{measured.metrics_error}</code></p>{/if}
			{:else}<p>{t('hostHealth.unmeasured')}</p>{/if}
		</section>
	</div>
	<HostSensorDetail {row} {sources} />
	<p>{t('hostHealth.evidence')}</p>
</div>

<style>
	.host-facts.host-facts { display: grid; grid-template-columns: fit-content(45%) minmax(0, 1fr); gap: 0.25rem 0.75rem; margin: 0; }
	.host-facts dt { color: var(--color-ink-2); }
	.host-facts dd { min-width: 0; margin: 0; color: var(--color-ink-1); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
	.host-signal { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.5rem; }
	.host-signal :global(.pill) { font-size: 0.75rem; }
</style>
