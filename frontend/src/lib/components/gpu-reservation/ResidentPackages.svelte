<script lang="ts">
	import { onMount } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Field, FormModal, Pill, SelectionCheckbox, TextInput, ToggleGroup } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-packages';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import {
		PACKAGES_PATH, bookingsKey, gpuStateText, packageErrorText, packageKindText, packageOsText, packagePhaseText,
		packageStatusText, packageStatusTone, parsePackages,
		type PackageAnswer, type PackageInstance, type PackageOperation, type PackageView, type UpdateMode,
	} from '$lib/utils/gpuPackages';
	import PackageBookings from './PackageBookings.svelte';
	import ResidentPackageDetail from './ResidentPackageDetail.svelte';
	import ResidentPackagesReview from './ResidentPackagesReview.svelte';
	import { residentSettingsHref } from './residentDetailLink';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import PackageRebootBlocked from './PackageRebootBlocked.svelte';

	/** For domain managers. Mount it once per session scope; a renewed token is picked up by the next request. */
	let { token, projectId }: { token: string; projectId: string } = $props();
	const id = $props.id();
	const controller = new AbortController();
	const chosen = new SvelteSet<string>();
	let view = $state.raw<PackageView | null>(null);
	let loadError = $state(false);
	let update = $state<UpdateMode>('all');
	let text = $state('');
	let includeGpu = $state(false);
	let sending = $state(false);
	let error = $state('');
	/** Why the last request was refused, per instance; one refusal never hides the others. */
	let refused = $state.raw<Record<string, string>>({});
	let reviewing = $state.raw<string[] | null>(null);
	let rebooting = $state<string | null>(null);
	let rebootAgreed = $state('');
	let opened = $state.raw<{ id: string; residentId: string; name: string } | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let read = 0;

	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const rows = $derived(view?.instances ?? []);
	const usable = $derived(rows.filter(row => !row.blocker));
	const selected = $derived(rows.filter(row => chosen.has(row.resident_id)));
	/** A new kernel or GPU driver works only after a restart, so the server refuses it where restarts are forbidden. */
	const keepsKernel = (row: PackageInstance) => includeGpu && row.reboot_allowed === false;
	const checkable = $derived(selected.filter(row => !row.blocker && !keepsKernel(row)));
	const kept = $derived(selected.filter(keepsKernel));
	const parsed = $derived(parsePackages(text));
	const max = $derived(view?.max_packages ?? 32);
	const packagesError = $derived(parsed.invalid.length ? t('packages.invalid', { names: parsed.invalid.join(', ') })
		: parsed.names.length > max ? t('packages.tooMany', { max }) : undefined);
	const ready = $derived(selected.filter(runnable));
	const review = $derived(reviewing ? rows.filter(row => reviewing!.includes(row.resident_id) && runnable(row)) : []);
	const reboot = $derived(rows.find(row => row.resident_id === rebooting) ?? null);
	const rebootReady = $derived(Boolean(reboot && !reboot.blocker && reboot.reboot_allowed !== false && rebootAgreed === bookingsKey(reboot.affected)));

	/** A run repeats a check, so that check must have been made for what is chosen now. */
	function runnable(row: PackageInstance): boolean {
		const checked = row.reported?.request;
		return Boolean(!row.blocker && !keepsKernel(row) && row.check_id && checked && !packagesError && (update !== 'none' || parsed.names.length)
			&& checked.update === update && checked.include_gpu === includeGpu
			&& [...checked.packages].sort().join() === [...parsed.names].sort().join());
	}

	async function refresh(): Promise<void> {
		if (controller.signal.aborted) return;
		clearTimeout(timer);
		const current = ++read;
		const stale = () => controller.signal.aborted || current !== read;
		try {
			const next = await api.get<PackageView>(PACKAGES_PATH, token, projectId, { signal: controller.signal, refresh: true });
			if (stale()) return;
			view = next;
			loadError = false;
		} catch {
			if (!stale()) loadError = true;
		} finally {
			if (!stale()) timer = setTimeout(() => void refresh(), rows.some(row => row.operation?.status === 'working') ? 4000 : 30000);
		}
	}

	onMount(() => {
		void refresh();
		return () => { controller.abort(); clearTimeout(timer); };
	});

	/** True when at least one instance accepted the request. */
	async function send(path: string, body: object): Promise<boolean> {
		if (sending) return false;
		sending = true;
		error = '';
		refused = {};
		let accepted = false;
		try {
			const answer = await api.post<PackageAnswer>(`${PACKAGES_PATH}${path}`, body, token, projectId, { signal: controller.signal });
			refused = Object.fromEntries((answer.items ?? []).filter(item => item.error_code).map(item => [item.resident_id, item.error_code!]));
			accepted = !answer.items || answer.items.some(item => item.operation);
			if (!accepted) error = [...new Set(Object.values(refused).map(packageErrorText))].join(' ');
		} catch (caught) {
			// A refused request changed nothing; after any other failure it may have been accepted.
			error = caught instanceof ApiError && caught.status >= 400 && caught.status < 500 ? t('requestInvalid') : t('requestFailed');
		} finally {
			if (!controller.signal.aborted) {
				await refresh();
				sending = false;
			}
		}
		return accepted;
	}

	function check(): void {
		if (packagesError || !checkable.length) return;
		void send('/check', {
			resident_ids: checkable.map(row => row.resident_id), update, packages: parsed.names, include_gpu: includeGpu,
		});
	}

	async function restart(): Promise<void> {
		if (!reboot || !rebootReady) return;
		if (await send('/reboot', { instances: [{ resident_id: reboot.resident_id, affected_ids: reboot.affected.map(row => row.id) }] })) rebooting = null;
	}

	function toggle(residentId: string): void {
		if (!chosen.delete(residentId)) chosen.add(residentId);
	}
	function toggleAll(): void {
		const all = usable.every(row => chosen.has(row.resident_id));
		for (const row of usable) if (all) chosen.delete(row.resident_id); else chosen.add(row.resident_id);
	}
	const time = (value: string) => date.format(new Date(value));
</script>

{#snippet progress(row: PackageInstance, operation: PackageOperation)}
	{#if operation.status === 'working'}
		<LoadingState variant="inline" label={`${packageKindText(operation.kind)}: ${packagePhaseText(operation)}`} />
		{#if operation.cancel_requested}<p class="text-sm text-ink-2">{t('cancel.requested')}</p>{/if}
	{:else}
		<p class="flex flex-wrap items-center gap-2 text-sm text-ink-2">
			<Pill tone={packageStatusTone(operation.status)}>{packageStatusText(operation.status)}</Pill>
			<span class="min-w-0 break-words">{t('row.lastRun', { kind: packageKindText(operation.kind), actor: operation.actor, time: time(operation.finished_at ?? operation.created_at) })}</span>
			{#if operation.kind === 'run' && operation.report?.totals}<span>{t('row.changed', { count: operation.report.totals.changed })}</span>{/if}
		</p>
	{/if}
	{#if operation.error_code}
		<Alert flat tone={operation.status === 'failed' ? 'danger' : 'warning'}>{packageErrorText(operation.error_code)}</Alert>
	{/if}
{/snippet}

<section aria-labelledby={`${id}-title`} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div>
		<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('title')}</h2>
		<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('description')}</p>
	</div>
	{#if loadError}
		<Alert flat tone="warning">
			{t('loadFailed')}
			{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => void refresh()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{/if}
	{#if !view}
		{#if !loadError}<LoadingState variant="section" />{/if}
	{:else if !rows.length}
		<p class="text-sm text-ink-2">{t('empty')}</p>
	{:else}
		<fieldset class="min-w-0 space-y-4" disabled={sending}>
			<legend class="sr-only">{t('options')}</legend>
			<div class="space-y-1">
				<p class="text-sm font-medium text-ink-0" aria-hidden="true">{t('update')}</p>
				<ToggleGroup value={update} ariaLabel={t('update')} onchange={(value) => { update = value as UpdateMode; }} options={[
					{ value: 'all', label: t('update.all') },
					{ value: 'security', label: t('update.security') },
					{ value: 'none', label: t('update.none') },
				]} />
			</div>
			<Field label={t('packages')} for={`${id}-packages`} help={t('packages.help', { max })} error={packagesError}>
				<TextInput id={`${id}-packages`} bind:value={text} maxlength={4000} autocomplete="off" spellcheck={false} ariaInvalid={Boolean(packagesError)} />
			</Field>
			<div>
				<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-0">
					<input type="checkbox" class="accent-accent" bind:checked={includeGpu} aria-describedby={`${id}-gpu`} />
					{t('includeGpu')}
				</label>
				<p id={`${id}-gpu`} class="max-w-3xl text-sm text-ink-2">{t('includeGpu.help')}</p>
			</div>
			{#if kept.length}
				<Alert flat tone="warning">
					{t('includeGpu.blocked', { names: kept.map(row => row.name).join(', ') })}
					{#snippet actions()}
						{#each kept as row (row.resident_id)}
							<Button variant="secondary" size="sm" href={residentSettingsHref(row.resident_id)}>{tr('settings.title')}: {row.name}</Button>
						{/each}
					{/snippet}
				</Alert>
			{/if}
		</fieldset>

		<div class="flex flex-wrap items-center gap-3 border-t border-line pt-4">
			<SelectionCheckbox ariaLabel={t('selectAll')} checked={usable.length > 0 && usable.every(row => chosen.has(row.resident_id))}
				indeterminate={selected.length > 0 && !usable.every(row => chosen.has(row.resident_id))} disabled={sending || !usable.length} onclick={toggleAll} />
			<span class="text-sm text-ink-1" role="status">{t('selected', { count: selected.length })}</span>
			<div class="ms-auto flex flex-wrap gap-2">
				<Button variant="secondary" disabled={sending || !checkable.length || Boolean(packagesError)} onclick={check}>{t('check')}</Button>
				<Button disabled={sending || !ready.length} onclick={() => { error = ''; reviewing = selected.map(row => row.resident_id); }}>{t('review')}</Button>
			</div>
		</div>
		{#if selected.length && !ready.length && !selected.some(row => row.operation?.status === 'working')}<p class="text-sm text-ink-2">{t('review.none')}</p>{/if}
		{#if error && !reviewing && !rebooting}<Alert flat tone="danger">{error}</Alert>{/if}

		<ul class="divide-y divide-line border-y border-line">
			{#each rows as row (row.resident_id)}
				{@const report = row.reported?.report}
				<li class="flex min-w-0 items-start gap-3 py-4">
					<SelectionCheckbox ariaLabel={t('select', { name: row.name })} checked={chosen.has(row.resident_id)}
						disabled={sending || (Boolean(row.blocker) && !chosen.has(row.resident_id))} onclick={() => toggle(row.resident_id)} />
					<div class="min-w-0 flex-1 space-y-2">
						<div class="flex flex-wrap items-center gap-2">
							<span class="break-words font-medium text-ink-0">{row.name}</span>
							{#if report?.reboot_required}<Pill tone="warning">{t('row.reboot')}</Pill>{/if}
							{#if row.affected.length}<Pill tone="info">{t('row.bookings', { count: row.affected.length })}</Pill>{/if}
						</div>
						{#if report && row.reported}
							<p class="text-sm text-ink-1">
								{#if report.os}{packageOsText(report.os)} · {/if}{t('row.pending', { pending: report.totals?.pending ?? 0, security: report.totals?.security ?? 0 })}{#if report.totals?.held}
									· {t('row.held', { count: report.totals.held })}{/if}
							</p>
							<p class="text-sm text-ink-2">{t('row.reported', { time: time(row.reported.finished_at ?? row.reported.created_at) })}</p>
							{#if report.gpu}
								{#if ['ok', 'absent'].includes(report.gpu.state)}<p class="text-sm text-ink-2">{gpuStateText(report.gpu)}</p>
								{:else}<Alert flat tone="danger">{gpuStateText(report.gpu)}</Alert>{/if}
							{/if}
						{:else}
							<p class="text-sm text-ink-2">{t('row.unchecked')}</p>
						{/if}
						{#if row.operation}{@render progress(row, row.operation)}{/if}
						{#if refused[row.resident_id]}
							<Alert flat tone="danger">{packageErrorText(refused[row.resident_id])}</Alert>
						{:else if row.blocker && row.operation?.status !== 'working'}
							<p class="text-sm text-ink-2">{packageErrorText(row.blocker)}</p>
						{/if}
						{#if report?.reboot_required && row.reboot_allowed === false}<PackageRebootBlocked flat residentId={row.resident_id} />{/if}
						<div class="flex flex-wrap gap-2">
							{#if row.operation}
								<Button variant="secondary" size="sm" ariaLabel={`${t('details')} ${row.name}`} onclick={() => { opened = { id: row.operation!.id, residentId: row.resident_id, name: row.name }; }}>{t('details')}</Button>
								{#if row.operation.status === 'working' && !row.operation.cancel_requested}
									<Button variant="danger-outline" size="sm" ariaLabel={`${t('cancel')} ${row.name}`} disabled={sending} onclick={() => void send(`/${encodeURIComponent(row.operation!.id)}/cancel`, {})}>{t('cancel')}</Button>
								{/if}
							{/if}
							{#if report?.reboot_required && !row.blocker && row.reboot_allowed !== false}
								<Button variant="danger-outline" size="sm" ariaLabel={t('reboot.title', { name: row.name })} disabled={sending}
									onclick={() => { error = ''; rebootAgreed = ''; rebooting = row.resident_id; }}>{t('reboot.action')}</Button>
							{/if}
						</div>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</section>

{#if reviewing}
	<ResidentPackagesReview instances={review} skipped={selected.filter(row => reviewing?.includes(row.resident_id) && !review.includes(row)).map(row => row.name)}
		request={{ update, packages: parsed.names, include_gpu: includeGpu }} {token} {projectId} {sending} {error}
		onclose={() => { reviewing = null; }}
		onstart={async (instances) => { if (await send('/run', { instances })) reviewing = null; }} />
{/if}
{#if reboot}
	<FormModal open title={t('reboot.title', { name: reboot.name })} submitting={sending} onClose={() => { rebooting = null; }}>
		<div class="space-y-4">
			<p class="text-sm text-ink-1">{t('reboot.description')}</p>
			<PackageBookings bookings={reboot.affected} agreed={rebootAgreed === bookingsKey(reboot.affected)} disabled={sending}
				onagree={(agreed) => { rebootAgreed = agreed ? bookingsKey(reboot!.affected) : ''; }} />
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { rebooting = null; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!rebootReady || sending} onclick={() => void restart()}>{t('reboot.action')}</Button>
		{/snippet}
	</FormModal>
{/if}
{#if opened}
	{#key opened.id}
		<ResidentPackageDetail operationId={opened.id} name={opened.name} residentId={opened.residentId} rebootAllowed={rows.find(row => row.resident_id === opened?.residentId)?.reboot_allowed !== false} {token} {projectId} onclose={() => { opened = null; }} />
	{/key}
{/if}
