<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Pill } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { t as tp } from '$lib/i18n/ns/gpu-packages';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import {
		REQUESTS_PATH, isOpen, packageRequestErrorText, requestStateText, requestStateTone, type ManagedPackageRequest,
	} from '$lib/utils/gpuPackageRequests';
	import PackageChange from './PackageChange.svelte';

	/** For domain managers: what waits for a decision, then what was decided. */
	let { token, projectId }: { token: string; projectId: string } = $props();
	const id = $props.id();
	const controller = new AbortController();
	let items = $state.raw<ManagedPackageRequest[] | null>(null);
	let loadError = $state(false);
	let reviewing = $state.raw<ManagedPackageRequest | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	const time = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const waiting = $derived((items ?? []).filter(row => isOpen(row.state)));
	const decided = $derived((items ?? []).filter(row => !isOpen(row.state)));
	const at = (value: string) => time.format(new Date(value));

	async function load(): Promise<void> {
		clearTimeout(timer);
		try {
			const answer = await api.get<{ items: ManagedPackageRequest[] }>(REQUESTS_PATH, token, projectId, { signal: controller.signal, refresh: true });
			if (controller.signal.aborted) return;
			items = answer.items;
			loadError = false;
		} catch {
			if (controller.signal.aborted) return;
			loadError = true;
		}
		timer = setTimeout(() => void load(), waiting.some(row => row.state !== 'requested') ? 8000 : 60000);
	}
	onMount(() => {
		void load();
		return () => { controller.abort(); clearTimeout(timer); };
	});
</script>

{#snippet entry(row: ManagedPackageRequest)}
	<li class="flex min-w-0 flex-wrap items-start justify-between gap-3 py-3 text-sm">
		<div class="min-w-0 space-y-1">
			<div class="flex flex-wrap items-center gap-2">
				<code class="min-w-0 break-all font-mono text-ink-0">{(row.approved_packages ?? row.packages).join(', ')}</code>
				<Pill tone={requestStateTone(row.state)}>{requestStateText(row.state)}</Pill>
			</div>
			<p class="break-words text-ink-1">{row.name} · {row.user} · <time datetime={row.created_at}>{at(row.created_at)}</time></p>
			{#if row.repository}<p class="break-all text-ink-2">{t('request.repository', { address: row.repository.address })}</p>{/if}
			<p class="whitespace-pre-wrap break-words text-ink-2">{row.reason}</p>
			{#if row.booking}<p class="text-ink-2">{t('queue.booking', { start: at(row.booking.starts_at), end: at(row.booking.ends_at) })}</p>
			{:else if row.state === 'requested'}<p class="text-state-warning-text">{t('queue.bookingEnded')}</p>{/if}
			{#if row.decided_by}<p class="break-words text-ink-2">{t('queue.decidedBy', { name: row.decided_by })}</p>{/if}
			{#if row.decision_note}<p class="whitespace-pre-wrap break-words text-ink-1">{t('request.answer', { note: row.decision_note })}</p>{/if}
			{#if row.error_code}<p class="break-words text-state-danger-text">{packageRequestErrorText(row.error_code)}</p>{/if}
		</div>
		{#if row.state === 'requested'}
			<Button size="sm" ariaLabel={`${t('queue.review')}: ${row.user}, ${row.packages.join(', ')}`} onclick={() => { reviewing = row; }}>{t('queue.review')}</Button>
		{/if}
	</li>
{/snippet}

<section class="min-w-0 space-y-3" aria-labelledby={`${id}-title`}>
	<div>
		<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('queue.title')}</h2>
		<p class="text-sm text-ink-2">{t('queue.description')}</p>
	</div>
	{#if loadError}
		<Alert flat tone="warning">
			{tp('loadFailed')}
			{#snippet actions()}<Button variant="secondary" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{/if}
	{#if items}
		{#if waiting.length}
			<ul class="divide-y divide-line border-y border-line" role="list">{#each waiting as row (row.id)}{@render entry(row)}{/each}</ul>
		{:else}
			<p class="text-sm text-ink-2">{t('queue.empty')}</p>
		{/if}
		{#if decided.length}
			<details>
				<summary class="flex min-h-11 cursor-pointer items-center text-sm text-ink-1">{t('queue.decided', { count: decided.length })}</summary>
				<ul class="divide-y divide-line border-y border-line" role="list">{#each decided as row (row.id)}{@render entry(row)}{/each}</ul>
			</details>
		{/if}
	{:else if !loadError}
		<LoadingState variant="section" />
	{/if}
</section>

{#if reviewing}
	<PackageChange resident={{ id: reviewing.resident_id, name: reviewing.name }} request={reviewing} {token} {projectId} onclose={() => { reviewing = null; void load(); }} />
{/if}
