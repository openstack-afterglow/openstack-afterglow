<script lang="ts">
	import { onMount } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { api } from '$lib/api/client';
	import { Alert, Button, Field, FormModal, TextareaInput, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { t as tp } from '$lib/i18n/ns/gpu-packages';
	import { formatObjectSize } from '$lib/utils/format';
	import {
		REQUESTS_PATH, callErrorText, packageRequestErrorText, type ManagedPackageRequest,
		type SimulationDetail,
	} from '$lib/utils/gpuPackageRequests';
	import {
		PACKAGES_PATH, bookingsKey, packagePhaseText, packageStatusText, packageStatusTone, parsePackages,
		type PackageAnswer, type PackageBooking, type PackageDetail, type PackageOperation, type PackageView,
	} from '$lib/utils/gpuPackages';
	import PackageBookings from '../PackageBookings.svelte';
	import PackageRows from '../PackageRows.svelte';
	import ApprovedAptTemplatePicker from './ApprovedAptTemplatePicker.svelte';
	import type { AptTemplate } from '$lib/utils/gpuAptTemplates';

	/**
	 * A manager installs packages: choose an approved recipe or plain packages, simulate on the instance, agree to exactly that.
	 * With a request the last step approves it. Every change of the input makes the simulation void.
	 */
	let { resident, request, token, projectId, onclose }: {
		resident: { id: string; name: string };
		request?: ManagedPackageRequest;
		token: string;
		projectId: string;
		onclose: () => void;
	} = $props();
	const id = $props.id();
	const MAX = 32;
	const controller = new AbortController();
	const options = { signal: controller.signal };
	// svelte-ignore state_referenced_locally (one dialog is for one request)
	const wanted = request?.packages ?? [];
	const chosen = new SvelteSet<string>(wanted);
	let text = $state('');
	let template = $state.raw<AptTemplate | null>(null);
	let includeGpu = $state(false);
	let simulated = $state.raw<{ key: string; detail: SimulationDetail; bookings: PackageBooking[] } | null>(null);
	let running = $state.raw<PackageOperation | null>(null);
	let busy = $state<'' | 'simulation' | 'decision'>('');
	let phase = $state('');
	let error = $state('');
	let bookingsAgreed = $state('');
	let rejecting = $state(false);
	let reason = $state('');

	const parsed = $derived(parsePackages(text));
	const names = $derived(request ? wanted.filter(name => chosen.has(name)) : parsed.names);
	const namesError = $derived(parsed.invalid.length ? tp('packages.invalid', { names: parsed.invalid.join(', ') })
		: parsed.names.length > MAX ? tp('packages.tooMany', { max: MAX }) : undefined);
	const recipe = $derived(request?.template ?? template);
	const inputKey = $derived(JSON.stringify([recipe?.id, recipe?.version, recipe ? [] : names, includeGpu]));
	const shown = $derived(simulated?.key === inputKey ? simulated : null);
	const install = $derived(shown?.detail.report?.steps?.install);
	const removals = $derived([...new Set((shown?.detail.removals ?? []).map(row => row.name))]);
	const possible = $derived(Boolean(shown?.detail.digest && install && install.state !== 'failed' && !removals.length));
	const space = $derived(shown?.detail.space_kib?.install);
	const canSimulate = $derived(!busy && Boolean(recipe || (!namesError && names.length)));
	const canStart = $derived(!busy && possible && bookingsAgreed === bookingsKey(shown?.bookings ?? []) + '.');
	const ended = $derived(Boolean(request && !request.booking));

	onMount(() => () => controller.abort());

	async function attempt(step: typeof busy, work: () => Promise<void>): Promise<void> {
		if (busy) return;
		busy = step;
		error = '';
		try {
			await work();
		} catch (caught) {
			if (!controller.signal.aborted) error = callErrorText(caught);
		} finally {
			busy = '';
			phase = '';
		}
	}

	/** Reads the operation until it ends. A lost answer is asked again: the instance works on without this page. */
	async function finished(operation: PackageOperation, onstep: (row: PackageOperation) => void): Promise<SimulationDetail | null> {
		let failures = 0;
		while (!controller.signal.aborted) {
			try {
				const row = await api.get<SimulationDetail>(`${PACKAGES_PATH}/${encodeURIComponent(operation.id)}`, token, projectId, { ...options, refresh: true });
				if (row.status !== 'working') return row;
				onstep(row);
				failures = 0;
			} catch (caught) {
				if (++failures > 5) throw caught;
			}
			await new Promise(resolve => setTimeout(resolve, 2500));
		}
		return null;
	}

	async function accepted(answer: PackageAnswer | PackageOperation): Promise<PackageOperation | null> {
		if (!('items' in answer)) return answer;
		const [item] = answer.items;
		if (item?.operation) return item.operation;
		error = packageRequestErrorText(item?.error_code ?? null);
		return null;
	}

	const simulate = () => attempt('simulation', async () => {
		const key = inputKey;
		simulated = null;
		bookingsAgreed = '';
		const choice = { include_gpu: includeGpu, ...(recipe ? (request ? {} : { template: { id: recipe.id, version: recipe.version } }) : { packages: names }) };
		const operation = await accepted(request
			? await api.post<PackageOperation>(`${REQUESTS_PATH}/${encodeURIComponent(request.id)}/check`, choice, token, projectId, options)
			: await api.post<PackageAnswer>(`${PACKAGES_PATH}/check`, { ...choice, resident_ids: [resident.id], update: 'none' }, token, projectId, options));
		if (!operation) return;
		const detail = await finished(operation, row => { phase = packagePhaseText(row); });
		if (!detail) return;
		const view = await api.get<PackageView>(PACKAGES_PATH, token, projectId, { ...options, refresh: true });
		simulated = { key, detail, bookings: view.instances.find(row => row.resident_id === resident.id)?.affected ?? [] };
		if (!simulated.bookings.length) bookingsAgreed = '.';
	});

	const start = () => attempt('decision', async () => {
		if (!shown) return;
		const agreed = {
			check_id: shown.detail.id, digest: shown.detail.digest, affected_ids: shown.bookings.map(row => row.id), removals,
		};
		const operation = await accepted(request
			? await api.post<PackageOperation>(`${REQUESTS_PATH}/${encodeURIComponent(request.id)}/approve`, agreed, token, projectId, options)
			: await api.post<PackageAnswer>(`${PACKAGES_PATH}/run`, { instances: [{ resident_id: resident.id, ...agreed }] }, token, projectId, options));
		if (!operation) {
			simulated = null; // What was agreed to is no longer what would happen.
			return;
		}
		running = operation;
		void finished(operation, row => { running = row; }).then(row => { if (row) running = row; }).catch(() => undefined);
	});

	const reject = () => attempt('decision', async () => {
		await api.post(`${REQUESTS_PATH}/${encodeURIComponent(request!.id)}/reject`, { reason: reason.trim() }, token, projectId, options);
		onclose();
	});
	const changes = $derived((shown?.detail.plan ?? []).map(row => ({
		name: row.name, old: row.old, new: row.new,
		note: [row.action === 'install' ? tp('run.installs') : '', (row as { origin?: string | null }).origin ?? ''].filter(Boolean).join(' · ') || undefined,
	})));
	const affected = (rows: { name: string; old: string; new: string }[] | null | undefined) => rows ?? [];
	const result = $derived(running as PackageDetail | null);
</script>

<FormModal open title={request ? t('change.request', { user: request.user }) : t('change.direct', { name: resident.name })} submitting={busy === 'decision'} onClose={onclose}>
	{#if running}
		<div class="space-y-4">
			{#if running.status === 'working'}
				<LoadingState variant="inline" label={packagePhaseText(running)} />
				<p class="text-sm text-ink-1">{t('change.running')}</p>
			{:else}
				<Alert tone={packageStatusTone(running.status) === 'success' ? 'success' : running.status === 'partial' ? 'warning' : 'danger'}>
					{packageStatusText(running.status)}{#if running.error_code}. {packageRequestErrorText(running.error_code)}{/if}
				</Alert>
				<PackageRows label={tp('detail.changed')} rows={result?.changed ?? []} />
			{/if}
		</div>
	{:else}
		<div class="space-y-6">
			<section class="space-y-4" aria-labelledby={`${id}-what`}>
				<h3 id={`${id}-what`} class="font-medium text-ink-0">{t('change.what')}</h3>
				{#if request}
					<p class="text-sm text-ink-2">{request.name}</p>
					<p class="whitespace-pre-wrap break-words text-sm text-ink-1">{request.reason}</p>
					{#if recipe}<p class="break-words text-sm text-ink-1">{recipe.name} · v{recipe.version}</p>
					{:else}<fieldset class="min-w-0">
						<legend class="text-sm text-ink-2">{t('change.part')}</legend>
						{#each wanted as name (name)}
							<label class="flex min-h-11 items-center gap-2 text-sm">
								<input type="checkbox" checked={chosen.has(name)} disabled={Boolean(busy)} onchange={() => { if (!chosen.delete(name)) chosen.add(name); }} />
								<code class="break-all font-mono text-ink-0">{name}</code>
							</label>
						{/each}
					</fieldset>{/if}
				{:else}
					<ApprovedAptTemplatePicker {token} {projectId} bind:value={template} disabled={Boolean(busy)} />
					{#if !template}
						<Field label={tp('packages')} for={`${id}-packages`} help={tp('packages.help', { max: MAX })} error={namesError}>
							<TextInput id={`${id}-packages`} bind:value={text} maxlength={4000} autocomplete="off" spellcheck={false} disabled={Boolean(busy)} ariaInvalid={Boolean(namesError)} />
						</Field>
					{/if}
				{/if}
				<div>
					<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={includeGpu} disabled={Boolean(busy)} />{tp('includeGpu')}</label>
					{#if includeGpu}<Alert flat tone="danger">{tp('run.gpuIncluded')}</Alert>{/if}
				</div>
			</section>

			<section class="space-y-3 border-t border-line pt-4" aria-labelledby={`${id}-simulation`}>
				<div class="flex flex-wrap items-center justify-between gap-2">
					<h3 id={`${id}-simulation`} class="font-medium text-ink-0">{t('change.simulation')}</h3>
					<Button size="sm" variant="secondary" disabled={!canSimulate} onclick={() => void simulate()}>{t('change.simulate')}</Button>
				</div>
				<p class="text-sm text-ink-2">{t('change.simulateHelp')}</p>
				{#if busy === 'simulation'}<LoadingState variant="inline" label={phase || undefined} />{/if}
				{#if simulated && !shown}<Alert flat tone="warning">{t('change.stale')}</Alert>{/if}
				{#if shown}
					{@const detail = shown.detail}
					{#if !possible}
						<Alert tone="danger" title={t('change.blocked')}>{packageRequestErrorText(install?.code ?? detail.error_code)}</Alert>
					{/if}
					{#if detail.unknown?.length}<p class="text-sm text-ink-1">{tp('detail.unknown', { names: detail.unknown.join(', ') })}</p>{/if}
					{#if detail.blocked?.length}<p class="text-sm text-ink-1">{tp('detail.blocked', { names: detail.blocked.join(', ') })}</p>{/if}
					{#if changes.length}<PackageRows label={tp('run.plan', { count: changes.length })} rows={changes} />
					{:else if names.length && possible}<p class="text-sm text-ink-1">{tp('run.nothing')}</p>{/if}
					{#if space}<p class="text-sm text-ink-2">{t('change.space', { download: formatObjectSize(space.download * 1024), installed: formatObjectSize(space.installed * 1024) })}</p>{/if}
					<PackageRows label={t('change.affectsNow')} rows={affected(detail.affects_now)} />
					<PackageRows label={t('change.affectsNormal')} rows={affected(detail.affects_normal)} />
					{#if removals.length}
						<Alert tone="danger" title={tp('removals.title', { count: removals.length })}>
							<p class="break-words font-mono text-sm">{removals.join(', ')}</p>
						</Alert>
					{/if}
					{#if possible}
						<Alert flat tone="warning">{t('change.services')}{#if recipe} {t('change.rollback')}{/if}</Alert>
						<PackageBookings bookings={shown.bookings} agreed={bookingsAgreed === bookingsKey(shown.bookings) + '.'} disabled={Boolean(busy)}
							onagree={(agreed) => { bookingsAgreed = agreed ? bookingsKey(shown!.bookings) + '.' : ''; }} />
					{/if}
				{/if}
			</section>
			{#if ended}<Alert tone="warning">{t('queue.bookingEnded')}</Alert>{/if}
			{#if rejecting}
				<Field label={t('change.rejectReason')} for={`${id}-reject`} required>
					<TextareaInput id={`${id}-reject`} bind:value={reason} rows={3} maxlength={500} disabled={Boolean(busy)} />
				</Field>
			{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
	{/if}
	{#snippet actions()}
		{#if running}
			<Button variant="secondary" onclick={onclose}>{tc('actions.close')}</Button>
		{:else}
			<Button variant="secondary" disabled={busy === 'decision'} onclick={onclose}>{tc('actions.close')}</Button>
			{#if request && !rejecting}<Button variant="danger-outline" disabled={Boolean(busy)} onclick={() => { rejecting = true; }}>{t('change.reject')}</Button>{/if}
			{#if rejecting}
				<Button variant="danger" disabled={Boolean(busy) || !reason.trim()} onclick={() => void reject()}>{t('change.reject')}</Button>
			{:else}
				<Button disabled={!canStart || ended} onclick={() => void start()}>{request ? t('change.approve') : names.length ? t('change.install') : t('change.add')}</Button>
			{/if}
		{/if}
	{/snippet}
</FormModal>
