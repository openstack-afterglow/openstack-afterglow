<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Pill } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ProtectionDetail, ProtectionLane, ProtectionResult, RecoveryPointInfo } from '$lib/types/residentProtection';
	import { reservationErrorCodeText, reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { protectionResultLabel, protectionRunErrorText, protectionStateLabel, protectionStateTone } from '$lib/utils/residentProtection';
	import ResidentProtectionDialog from './ResidentProtectionDialog.svelte';

	/** Periodic snapshots and backups of one managed instance's boot disk. */
	let { residentId, token, projectId }: { residentId: string; token: string; projectId: string } = $props();
	const id = $props.id();
	let detail = $state.raw<ProtectionDetail | null>(null);
	let loadError = $state(false);
	let editing = $state(false);
	let sending = $state(false);
	let error = $state('');
	let reads = 0;

	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const path = $derived(`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/protection`);
	const exists = $derived(detail?.state === 'on' || detail?.state === 'paused');
	const keeps = $derived({ snapshotDaily: detail?.snapshot?.keep_daily ?? 0, backupWeekly: detail?.backup?.keep_weekly ?? 0 });
	// Set on the volume pages. Pausing here would drop these other tiers, so it is left to those pages.
	const custom = $derived(Boolean(detail && [detail.snapshot?.keep_weekly, detail.snapshot?.keep_monthly,
		detail.backup?.keep_daily, detail.backup?.keep_monthly].some(Boolean)));

	$effect(() => {
		void path;
		void token;
		void projectId;
		detail = null;
		editing = false;
		error = '';
		untrack(() => void load());
		const timer = setInterval(() => { if (!editing && !sending) void load(); }, 60_000);
		return () => { clearInterval(timer); reads += 1; };
	});

	async function load(): Promise<void> {
		const mine = ++reads;
		try {
			const next = await api.get<ProtectionDetail>(path, token, projectId, { refresh: true });
			if (mine !== reads) return;
			detail = next;
			loadError = false;
		} catch {
			if (mine === reads) loadError = true;
		}
	}

	async function change(run: () => Promise<string | null | undefined>): Promise<void> {
		if (sending) return;
		sending = true;
		error = '';
		try {
			const code = await run();
			if (code) error = reservationErrorCodeText(code) ?? tr('error.generic');
		} catch (caught) {
			error = reservationErrorText(caught, tr('error.generic'));
		} finally {
			sending = false;
		}
		await load();
	}

	function setEnabled(enabled: boolean): void {
		void change(async () => {
			// Copying the running disk was agreed to when the policy was turned on.
			const { results } = await api.put<ProtectionResult>('/api/v1/gpu-reservations/resident-protection', {
				resident_ids: [residentId], snapshot_daily: keeps.snapshotDaily, backup_weekly: keeps.backupWeekly, force: true, enabled,
			}, token, projectId);
			return results[0]?.error_code;
		});
	}

	async function turnOff(): Promise<void> {
		if (!detail || !await confirmDialog(t('detail.turnOffConfirm', { name: detail.name }))) return;
		await change(async () => { await api.delete(path, token, projectId); return null; });
	}
</script>

{#snippet lane(title: string, config: ProtectionLane | null)}
	<div class="min-w-0 space-y-1">
		<h3 class="font-medium text-ink-0">{title}</h3>
		{#if config}
			<p class="text-sm text-ink-1">{[
				config.keep_daily ? t('lane.keepDaily', { count: config.keep_daily }) : '',
				config.keep_weekly ? t('lane.keepWeekly', { count: config.keep_weekly }) : '',
				config.keep_monthly ? t('lane.keepMonthly', { count: config.keep_monthly }) : '',
			].filter(Boolean).join(' · ')}</p>
			<p class="text-sm text-ink-2">
				{#if config.running}{t('lane.running')}
				{:else if config.waiting}{t('lane.waiting')}
				{:else if config.enabled && config.next_run_at}{t('lane.next')} <time datetime={config.next_run_at}>{date.format(new Date(config.next_run_at))}</time>
				{:else}{t('state.paused')}{/if}
			</p>
			<p class="text-sm text-ink-2">
				{#if config.last_run_at}{t('lane.last')} <time datetime={config.last_run_at}>{date.format(new Date(config.last_run_at))}</time> · {protectionResultLabel(config.last_status)}
				{:else}{t('lane.never')}{/if}
			</p>
			{#if config.last_error_code}<Alert tone="warning">{protectionRunErrorText(config.last_error_code)}</Alert>{/if}
		{:else}
			<p class="text-sm text-ink-2">{t('state.off')}</p>
		{/if}
	</div>
{/snippet}

{#snippet points(title: string, rows: RecoveryPointInfo[])}
	<div class="min-w-0">
		<h4 class="text-sm font-medium text-ink-0">{title}</h4>
		{#if rows.length}
			<ul class="max-h-56 divide-y divide-line overflow-y-auto" role="list">
				{#each rows as row (row.id)}
					<li class="py-2 text-sm">
						<p class="break-words text-ink-1">{row.name || row.id}</p>
						<p class="text-xs text-ink-2">{[
							row.created_at ? date.format(new Date(row.created_at)) : '',
							row.size === null ? '' : `${number.format(row.size)} GB`,
							row.automatic ? t('points.automatic') : t('points.manual'),
							typeof row.incremental !== 'boolean' ? '' : row.incremental ? t('points.incremental') : t('points.full'),
							row.status === 'available' ? '' : row.status ?? '',
						].filter(Boolean).join(' · ')}</p>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="text-sm text-ink-2">{t('points.none')}</p>
		{/if}
	</div>
{/snippet}

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('title')}</h2>
				<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('description')}</p>
			</div>
			{#if detail}<Pill tone={protectionStateTone(detail.state)}>{protectionStateLabel(detail.state)}</Pill>{/if}
		</div>
		{#if loadError}
			<Alert tone="warning" class="mt-3">
				{t('detail.loadFailed')}
				{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}
		{#if !detail && !loadError}
			<LoadingState variant="section" />
		{:else if detail}
			<div class="mt-4 min-w-0 space-y-4">
				{#if exists}
					<div class="grid gap-4 sm:grid-cols-2">
						{@render lane(t('lane.snapshot'), detail.snapshot)}
						{@render lane(t('lane.backup'), detail.backup)}
					</div>
				{:else if detail.state === 'pending'}
					<p class="text-sm text-ink-1">{t('detail.pending')}</p>
				{:else if detail.state === 'failed'}
					<Alert tone="danger">{t('detail.failed')} {protectionRunErrorText(detail.error_code ?? '')}</Alert>
				{:else}
					<p class="text-sm text-ink-1">{t('detail.off')}</p>
				{/if}
				{#if detail.status !== 'removing'}
					<div class="flex flex-wrap gap-2">
						<Button size="sm" disabled={sending} onclick={() => { editing = true; }}>{exists ? t('detail.change') : t('detail.setUp')}</Button>
						{#if exists && !custom}
							<Button size="sm" variant="secondary" disabled={sending} onclick={() => setEnabled(detail?.state === 'paused')}>{detail.state === 'paused' ? t('detail.resume') : t('detail.pause')}</Button>
						{/if}
						{#if detail.state !== 'off'}<Button size="sm" variant="danger-outline" disabled={sending} onclick={() => void turnOff()}>{t('detail.turnOff')}</Button>{/if}
					</div>
					{#if custom}<p class="text-sm text-ink-2">{t('detail.custom')}</p>{/if}
				{/if}
				<div class="space-y-3 border-t border-line pt-4">
					<h3 class="font-medium text-ink-0">{t('points.title')}</h3>
					{#if detail.points_available}
						<div class="grid gap-4 sm:grid-cols-2">
							{@render points(t('lane.snapshot'), detail.snapshots)}
							{@render points(t('lane.backup'), detail.backups)}
						</div>
					{:else}
						<Alert flat tone="warning">{t('points.unavailable')}</Alert>
					{/if}
					<p class="max-w-3xl text-sm text-ink-2">{t('form.crashConsistent')}</p>
					<p class="max-w-3xl text-sm text-ink-2">{t('restore.backup')}</p>
					<p class="max-w-3xl text-sm text-ink-2">{t('restore.snapshot')} <code class="break-all">openstack volume create --snapshot SNAPSHOT_ID NAME</code></p>
					{#if detail.project_id !== projectId}
						<p class="text-sm text-ink-2">{t('restore.otherProject')}</p>
					{:else if detail.boot_volume}
						<div class="flex flex-wrap gap-2">
							<Button size="sm" variant="secondary" href={`/dashboard/volumes/backups?volume=${encodeURIComponent(detail.boot_volume.id)}`}>{t('restore.openBackups')}</Button>
							<Button size="sm" variant="secondary" href={`/dashboard/volumes/${encodeURIComponent(detail.boot_volume.id)}`}>{t('restore.openVolume')}</Button>
						</div>
					{/if}
				</div>
			</div>
		{/if}
	</Card>
</section>

{#if detail && editing}
	<ResidentProtectionDialog residents={[detail]} window={detail.window} {token} {projectId}
		initial={exists ? keeps : { snapshotDaily: detail.defaults.snapshot_daily, backupWeekly: detail.defaults.backup_weekly }}
		onclose={() => { editing = false; }} onsaved={load} />
{/if}
