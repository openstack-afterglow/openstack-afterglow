<script lang="ts">
	import { Button, CompactResourceCard, Pill, ResponsiveTable, TableColumnHeader, TableShell } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { t as tl } from '$lib/i18n/ns/gpu-leave';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t as tg } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { Project } from '$lib/stores/auth';
	import type { ResidentBookingSummary, ResidentLaneMetrics, ResidentPower, ResidentStatus, TimelineMetricKey } from '$lib/types/gpuReservation';
	import { operationTime } from '$lib/utils/gpuOperationView';
	import { formatPercent, latestValue } from '$lib/utils/gpuTimeline';
	import { vpnErrorText } from '$lib/utils/gpuVpnErrors';
	import { residentOriginLabel, residentStateView, type ResidentStateView } from '$lib/utils/residentState';
	import { gpuLabel } from '$lib/utils/residentGpu';
	import GpuSpec from './GpuSpec.svelte';
	import ResidentPowerAction from './ResidentPowerAction.svelte';
	import { residentCanDelete, residentCanDisconnect, residentResizeErrorText } from '$lib/utils/residentStatus';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import { interceptResidentDetail, residentDetailHref, residentSettingsHref } from './residentDetailLink';

	let { rows: residents, usage, projects, now, fresh, ondelete, ondisconnect, onopendetail, powerDisabled, onpowerchanged }: {
		/** Null until the first answer. */
		rows: ResidentStatus[] | null;
		usage: ReadonlyMap<string, ResidentLaneMetrics>;
		projects: Project[];
		now: number;
		/** False when the server could not be asked recently: nothing may look healthy then. */
		fresh: boolean;
		onopendetail?: (id: string) => void;
		ondelete: (resident: ResidentStatus) => void;
		ondisconnect: (resident: ResidentStatus) => void;
		powerDisabled: boolean;
		onpowerchanged: (id: string, power: ResidentPower) => void;
	} = $props();

	interface Row { resident: ResidentStatus; state: ResidentStateView; project: string }
	const METRIC_MAX_AGE_MS = 10 * 60_000;
	let search = $state('');
	const rows = $derived((residents ?? []).map((resident): Row => ({
		resident, state: residentStateView(resident, now, fresh),
		project: projects.find((entry) => entry.id === resident.project_id)?.name ?? resident.project_id ?? '—',
	})));
	const columns = $derived.by((): TableColumn<Row>[] => [
		{ key: 'name', label: tr('resident.name'), value: (row) => row.resident.name, filterable: false },
		{ key: 'project', label: tg('column.project'), value: (row) => row.project },
		{ key: 'gpu', label: 'GPU', value: (row) => row.resident.gpu_profile || gpuLabel(row.resident) },
		{ key: 'state', label: tg('column.status'), value: (row) => row.state.label },
		{ key: 'access', label: t('list.address'), value: (row) => accessLabel(row.resident) },
	]);
	const view = createTableView<Row>({
		rows: () => rows, columns: () => columns, search: () => search, locale: intlLocale,
		searchable: ({ resident, project, state }) => [resident.name, project, state.label, gpuLabel(resident), resident.architecture ?? '', resident.cpu_model ?? '', resident.floating_ip ?? '', resident.fixed_ip ?? ''],
	});

	function accessLabel(resident: ResidentStatus): string {
		return resident.access_mode === 'private' ? t('access.private') : t('access.public');
	}
	function sshText(resident: ResidentStatus): string {
		return fresh ? t(`ssh.${resident.ssh}`) : t('ssh.unknown');
	}
	function checkedText({ check }: ResidentStatus): string {
		if (!check.checked_at) return t('check.never');
		const time = operationTime(check.checked_at);
		return check.state === 'current' ? t('check.at', { time }) : check.state === 'stopped' ? t('check.stopped', { time }) : t('check.stale', { time });
	}
	function bookingText(booking: ResidentBookingSummary, running: boolean): string {
		const user = booking.user ?? '—';
		return running ? t('booking.current', { user, time: operationTime(booking.ends_at) }) : t('booking.next', { user, time: operationTime(booking.starts_at) });
	}
	function reading(resident: ResidentStatus, key: TimelineMetricKey): number | null {
		const series = usage.get(resident.resident_id)?.metrics[key]?.series;
		const last = series?.at(-1);
		return last && now - last.ts * 1000 < METRIC_MAX_AGE_MS ? latestValue(series) : null;
	}
	/** Work that runs beside the lifecycle, and what went wrong with it. */
	function work({ resize, volumes, vpn }: ResidentStatus): { text: string; bad: boolean }[] {
		const lines: { text: string; bad: boolean }[] = [];
		if (resize && !resize.result) lines.push({ text: resize.error_code ? residentResizeErrorText(resize.error_code) : t('work.resizing'), bad: Boolean(resize.error_code) });
		else if (resize?.error_code) lines.push({ text: `${t('work.resizeFailed')} ${residentResizeErrorText(resize.error_code)}`, bad: true });
		if (volumes.total) lines.push({ text: t('work.volumes', { count: volumes.total }), bad: false });
		if (volumes.working) lines.push({ text: t('work.volumesWorking', { count: volumes.working }), bad: false });
		if (volumes.failed) lines.push({ text: t('work.volumesFailed', { count: volumes.failed }), bad: true });
		if (vpn.last_error_code) lines.push({ text: vpnErrorText(vpn.last_error_code), bad: true });
		else if (vpn.enabled) lines.push({ text: vpn.gateway === 'ready' ? t('work.vpnReady') : t('work.vpnNotReady'), bad: false });
		return lines;
	}
</script>

{#snippet tableState()}
	{#if residents === null}<LoadingState variant="surface" />
	{:else}<p class="text-sm text-ink-2">{residents.length ? t('list.noMatch') : tr('resident.empty')}</p>{/if}
{/snippet}

{#snippet instanceName({ resident }: Row)}
	<a class="block min-w-0 whitespace-normal [overflow-wrap:anywhere] font-medium text-accent underline underline-offset-2" href={residentDetailHref(resident.resident_id)} onclick={(event) => interceptResidentDetail(event, resident.resident_id, onopendetail)}>{resident.name}</a>
	<span class="block text-xs font-normal text-ink-2">{residentOriginLabel(resident.management)}</span>
{/snippet}

{#snippet status({ state }: Row)}
	<Pill tone={state.tone}>{state.label}</Pill>
	{#if state.step}<p class="mt-1 text-xs text-ink-1">{t('list.step', { current: state.step.index, total: state.step.total, step: state.step.label })}</p>{/if}
	{#if state.reason}<p class="mt-1 max-w-72 whitespace-normal break-words text-xs text-ink-1">{state.reason}</p>{/if}
	{#if state.action}<p class="mt-1 max-w-72 whitespace-normal break-words text-xs text-ink-2">{state.action}</p>{/if}
{/snippet}

{#snippet connection({ resident }: Row)}
	<span class="text-ink-2">{t('list.ssh')}:</span>
	<span class={fresh && resident.ssh === 'failed' ? 'text-state-danger-text' : 'text-ink-1'}>{sshText(resident)}</span>
	<p class="text-xs text-ink-2">{checkedText(resident)}</p>
{/snippet}

{#snippet address({ resident }: Row)}
	<span class="font-mono">{resident.floating_ip ?? resident.fixed_ip ?? '—'}{resident.external && resident.external.ssh_port !== 22 ? ` · ${te('port')} ${resident.external.ssh_port}` : ''}</span>
	<p class="text-xs text-ink-2">{accessLabel(resident)}</p>
{/snippet}

{#snippet bookings({ resident }: Row)}
	{#each resident.bookings.current as booking (booking.reservation_id)}<p>{bookingText(booking, true)}</p>{/each}
	{#if resident.bookings.next}<p class="text-ink-2">{bookingText(resident.bookings.next, false)}</p>
	{:else if !resident.bookings.current.length}<span class="text-ink-2">{t('booking.none')}</span>{/if}
{/snippet}

{#snippet load({ resident }: Row)}
	{@const system = resident.gpu_count === 0}
	{@const shared = resident.memory_kind === 'unified'}
	{@const gpu = reading(resident, system ? 'cpu' : 'gpu_util')}
	{@const memory = reading(resident, system || shared ? 'memory' : 'gpu_mem')}
	{#if gpu === null && memory === null}
		<span class="text-xs text-ink-2">{t('usage.none')}</span>
	{:else}
		<p class="text-xs tabular-nums text-ink-2">{system ? tr('timeline.cpu') : 'GPU'} {formatPercent(gpu)}</p>
		<p class="text-xs tabular-nums text-ink-2">{shared ? te('hardware.unified') : system ? tr('timeline.memory') : 'VRAM'} {formatPercent(memory)}</p>
	{/if}
{/snippet}

{#snippet extras({ resident }: Row)}
	{#each work(resident) as line (line.text)}<p class="max-w-56 whitespace-normal break-words {line.bad ? 'text-state-danger-text' : 'text-ink-2'}">{line.text}</p>{:else}<span class="text-ink-2">—</span>{/each}
{/snippet}

{#snippet residentActions({ resident }: Row)}
	<div class="flex flex-wrap items-center gap-2 lg:flex-col lg:items-stretch">
		<Button variant="secondary" size="sm" href={residentDetailHref(resident.resident_id)} onclick={(event) => interceptResidentDetail(event, resident.resident_id, onopendetail)} ariaLabel={`${tg('detail.action')}: ${resident.name}`}>{tg('detail.action')}</Button>
		{#if !powerDisabled && resident.status !== 'removing' && resident.status !== 'disconnecting'}
			<Button variant="secondary" size="sm" href={residentSettingsHref(resident.resident_id)} ariaLabel={`${tg('settings.title')}: ${resident.name}`}>{tg('settings.title')}</Button>
		{/if}
		<ResidentPowerAction {resident} disabled={powerDisabled} onchanged={(power) => onpowerchanged(resident.resident_id, power)} />
		<Button variant="danger-outline" size="sm" ariaLabel={`${tl('action.disconnect')} ${resident.name}`} disabled={!residentCanDisconnect(resident)} onclick={() => ondisconnect(resident)}>{tl('action.disconnect')}</Button>
		{#if resident.management === 'managed'}<Button variant="danger-outline" size="sm" ariaLabel={`${tl('action.delete')} ${resident.name}`} disabled={!residentCanDelete(resident)} onclick={() => ondelete(resident)}>{tl('action.delete')}</Button>{/if}
	</div>
{/snippet}

<TableControls {view} id="gpu-resident-search" bind:search class="lg:hidden" />
<ResponsiveTable embedded>
	{#snippet cards()}
		{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
		{#each view.rows as row (row.resident.resident_id)}
			<CompactResourceCard>
				<h3>{@render instanceName(row)}</h3>
				<div>{@render status(row)}</div>
				<dl>
					<div><dt>{t('list.address')}</dt><dd>{@render address(row)}{@render connection(row)}</dd></div>
					<div><dt>{t('list.bookings')}</dt><dd>{@render bookings(row)}</dd></div>
				</dl>
				{#snippet details()}
					<dl>
						<div><dt>{tg('column.project')}</dt><dd>{row.project}</dd></div>
						<div><dt>GPU</dt><dd><GpuSpec row={row.resident} /></dd></div>
						<div><dt>{t('list.usage')}</dt><dd>{@render load(row)}</dd></div>
						<div><dt>{t('list.work')}</dt><dd>{@render extras(row)}</dd></div>
					</dl>
				{/snippet}
				{#snippet actions()}{@render residentActions(row)}{/snippet}
			</CompactResourceCard>
		{/each}
	{/snippet}
	<!-- Rows have several lines here: they need room to the dividers and start at the same height. -->
	<TableShell density="compact" class="[&_tbody_td]:py-3! [&_tbody_th]:py-3! [&_tbody_td]:align-top [&_tbody_th]:align-top">
		<table aria-label={tr('resident.title')}>
			<thead>
				<tr>
					<TableColumnHeader {view} columnKey="name" />
					<TableColumnHeader {view} columnKey="gpu" />
					<TableColumnHeader {view} columnKey="state" />
					<TableColumnHeader {view} columnKey="access" />
					<th scope="col">{t('list.bookings')}</th>
					<th scope="col"><span class="sr-only">{tg('detail.action')} / {tl('section.title')}</span></th>
				</tr>
			</thead>
			<tbody>
				{#if view.rows.length === 0}<TablePlaceholderRow colspan={6}>{@render tableState()}</TablePlaceholderRow>{/if}
				{#each view.rows as row (row.resident.resident_id)}
					<tr>
						<th scope="row" class="min-w-32 max-w-40 whitespace-normal">{@render instanceName(row)}<span class="block break-words text-xs font-normal text-ink-2">{tg('column.project')}: {row.project}</span></th>
						<td class="max-w-56 whitespace-normal break-words"><GpuSpec row={row.resident} />{@render load(row)}</td>
						<td class="min-w-52 max-w-56 whitespace-normal">{@render status(row)}{#if work(row.resident).length}<div class="mt-1 text-xs">{@render extras(row)}</div>{/if}</td>
						<td class="min-w-40 max-w-44 whitespace-normal">{@render address(row)}<div class="mt-1 text-xs">{@render connection(row)}</div></td>
						<td class="min-w-32 max-w-36 whitespace-normal">{@render bookings(row)}</td>
						<td>{@render residentActions(row)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</TableShell>
</ResponsiveTable>
