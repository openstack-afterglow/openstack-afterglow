<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Button, FormModal, Pill } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-packages';
	import {
		PACKAGES_PATH, bookingsKey, gpuStateText, packageErrorText, packageOsText, packageWarningText,
		type PackageDetail, type PackageInstance, type PackageRequest,
	} from '$lib/utils/gpuPackages';
	import PackageBookings from './PackageBookings.svelte';
	import PackageRows from './PackageRows.svelte';
	import PackageRebootBlocked from './PackageRebootBlocked.svelte';

	interface RunItem { resident_id: string; check_id: string; affected_ids: string[]; removals: string[] }
	let { instances, skipped, request, token, projectId, sending, error, onclose, onstart }: {
		/** The instances that can run now; one that another manager changes meanwhile leaves the list. */
		instances: PackageInstance[];
		skipped: string[];
		request: Pick<PackageRequest, 'update' | 'packages' | 'include_gpu'>;
		token: string;
		projectId: string;
		sending: boolean;
		error: string;
		onclose: () => void;
		onstart: (items: RunItem[]) => void;
	} = $props();
	const id = $props.id();
	const controller = new AbortController();
	let details = $state.raw<Record<string, PackageDetail>>({});
	let loadError = $state(false);
	// Each confirmation is for exactly what was shown: other bookings or another check withdraw it.
	let bookings = $state.raw<Record<string, string>>({});
	let removals = $state.raw<Record<string, string>>({});
	const loading: Record<string, true> = {};

	$effect(() => () => controller.abort());
	$effect(() => { for (const row of instances) void load(row.check_id!); });

	async function load(checkId: string): Promise<void> {
		if (loading[checkId]) return;
		loading[checkId] = true;
		try {
			const next = await api.get<PackageDetail>(`${PACKAGES_PATH}/${encodeURIComponent(checkId)}`, token, projectId, { signal: controller.signal });
			if (!controller.signal.aborted) details = { ...details, [checkId]: next };
		} catch {
			delete loading[checkId];
			if (!controller.signal.aborted) loadError = true;
		}
	}
	function retry(): void {
		loadError = false;
		for (const row of instances) if (!details[row.check_id!]) void load(row.check_id!);
	}

	const bookingsAgreed = (row: PackageInstance) => (bookings[row.resident_id] ?? '') === bookingsKey(row.affected);
	const removalsAgreed = (row: PackageInstance) => removals[row.resident_id] === row.check_id;
	const removalRequired = (row: PackageInstance) =>
		Object.values(row.reported?.report?.steps ?? {}).some(step => step.code === 'removal_required');
	const valid = $derived(instances.length > 0
		&& instances.every(row => details[row.check_id!] && bookingsAgreed(row) && (!removalRequired(row) || removalsAgreed(row)))
		&& instances.some(row => details[row.check_id!].plan?.length || (row.removals.length && removalsAgreed(row))));

	function start(): void {
		if (!valid || sending) return;
		onstart(instances.map(row => ({
			resident_id: row.resident_id,
			check_id: row.check_id!,
			affected_ids: row.affected.map(booking => booking.id),
			removals: row.removals.length && removalsAgreed(row) ? row.removals : [],
		})));
	}
</script>

<FormModal open title={t('run.title')} submitting={sending} onClose={onclose}>
	<div class="space-y-4">
		<div class="space-y-1 text-sm text-ink-1">
			{#if request.update !== 'none'}<p>{t('update')}: {request.update === 'all' ? t('update.all') : t('update.security')}</p>{/if}
			{#if request.packages.length}<p class="break-words">{t('run.install', { names: request.packages.join(', ') })}</p>{/if}
			<p>{t('run.keeps')}</p>
		</div>
		{#if request.include_gpu}<Alert tone="danger">{t('run.gpuIncluded')}</Alert>{/if}
		{#if skipped.length}<Alert tone="warning">{t('run.skipped', { names: skipped.join(', ') })}</Alert>{/if}
		{#if loadError}
			<Alert tone="danger">
				{t('loadFailed')}
				{#snippet actions()}<Button variant="secondary" onclick={retry}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#each instances as row (row.resident_id)}
			{@const detail = details[row.check_id!]}
			{@const report = row.reported!.report!}
			<section class="min-w-0 space-y-3 border-t border-line pt-4" aria-labelledby={`${id}-${row.resident_id}`}>
				<div class="flex flex-wrap items-center gap-2">
					<h3 id={`${id}-${row.resident_id}`} class="break-words font-medium text-ink-0">{row.name}</h3>
					{#if report.reboot_required}<Pill tone="warning">{t('row.reboot')}</Pill>{/if}
				</div>
				{#if report.reboot_required && row.reboot_allowed === false}<PackageRebootBlocked flat residentId={row.resident_id} />{/if}
				<p class="text-sm text-ink-2">
					{#if report.os}{packageOsText(report.os)} · {/if}{t('row.pending', { pending: report.totals?.pending ?? 0, security: report.totals?.security ?? 0 })}
				</p>
				{#if report.gpu}<p class="text-sm text-ink-2">{gpuStateText(report.gpu)}</p>{/if}
				{#each report.warnings ?? [] as code (code)}<Alert flat tone="warning">{packageWarningText(code)}</Alert>{/each}
				{#each ['upgrade', 'install'] as const as step (step)}
					{@const result = report.steps?.[step]}
					{#if result?.state === 'failed'}
						<Alert flat tone="danger">{step === 'upgrade' ? t('run.stepUpgrade') : t('run.stepInstall')}: {packageErrorText(result.code)}</Alert>
					{/if}
				{/each}
				{#if !detail}
					{#if !loadError}<LoadingState variant="section" />{/if}
				{:else}
					{#if detail.unknown?.length}<p class="text-sm text-ink-1">{t('detail.unknown', { names: detail.unknown.join(', ') })}</p>{/if}
					{#if detail.blocked?.length}<p class="text-sm text-ink-1">{t('detail.blocked', { names: detail.blocked.join(', ') })}</p>{/if}
					{#if detail.plan?.length}
						<PackageRows label={t('run.plan', { count: detail.plan.length })}
							rows={detail.plan.map(change => ({ ...change, note: change.action === 'install' ? t('run.installs') : undefined }))} />
					{:else}
						<p class="text-sm text-ink-1">{t('run.nothing')}</p>
					{/if}
					<PackageRows label={t('detail.held')} total={report.totals?.held}
						rows={(detail.pending ?? []).filter(change => change.hold).map(change => ({ ...change, note: change.hold === 'system' ? t('hold.system') : t('hold.protected') }))} />
					{#if row.removals.length}
						<Alert tone={removalRequired(row) ? 'danger' : 'warning'} title={t('removals.title', { count: row.removals.length })}>
							<p class="break-words font-mono text-sm">{row.removals.join(', ')}</p>
							<p class="mt-1">{removalRequired(row) ? t('removals.required') : t('removals.optional')}</p>
							<label class="mt-2 flex min-h-11 items-start gap-2 text-sm">
								<input type="checkbox" class="mt-1 shrink-0" checked={removalsAgreed(row)} disabled={sending}
									onchange={(event) => { removals = { ...removals, [row.resident_id]: event.currentTarget.checked ? row.check_id! : '' }; }} />
								{t('removals.agree')}
							</label>
						</Alert>
					{/if}
				{/if}
				<PackageBookings bookings={row.affected} agreed={bookingsAgreed(row)} disabled={sending}
					onagree={(agreed) => { bookings = { ...bookings, [row.resident_id]: agreed ? bookingsKey(row.affected) : '' }; }} />
			</section>
		{:else}
			<Alert tone="warning">{t('review.none')}</Alert>
		{/each}
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
	</div>
	{#snippet actions()}
		<Button variant="secondary" disabled={sending} onclick={onclose}>{tc('actions.cancel')}</Button>
		<Button variant="danger" disabled={!valid || sending} onclick={start}>{t('run.start')}</Button>
	{/snippet}
</FormModal>
