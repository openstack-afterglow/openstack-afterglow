<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Pill, SlideOver } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-packages';
	import {
		PACKAGES_PATH, gpuStateText, packageErrorText, packageKindText, packageOsText, packagePhaseText, packageStatusText,
		packageStatusTone, packageWarningText, type PackageDetail,
	} from '$lib/utils/gpuPackages';
	import PackageRows from './PackageRows.svelte';
	import PackageRebootBlocked from './PackageRebootBlocked.svelte';

	let { operationId, residentId, name, rebootAllowed = true, token, projectId, onclose }: {
		operationId: string;
		residentId: string;
		name: string;
		rebootAllowed?: boolean;
		token: string;
		projectId: string;
		onclose: () => void;
	} = $props();
	const id = $props.id();
	let detail = $state.raw<PackageDetail | null>(null);
	let loadError = $state(false);
	const report = $derived(detail?.report ?? null);
	const held = $derived((detail?.pending ?? []).filter(row => row.hold));
	const pending = $derived((detail?.pending ?? []).filter(row => !row.hold));
	const controller = new AbortController();
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function load(): Promise<void> {
		clearTimeout(timer);
		try {
			const next = await api.get<PackageDetail>(`${PACKAGES_PATH}/${encodeURIComponent(operationId)}`, token, projectId,
				{ signal: controller.signal, refresh: true });
			if (controller.signal.aborted) return;
			detail = next;
			loadError = false;
		} catch {
			if (controller.signal.aborted) return;
			loadError = true;
		}
		if (loadError || detail?.status === 'working') timer = setTimeout(() => void load(), 4000);
	}

	onMount(() => {
		void load();
		return () => { controller.abort(); clearTimeout(timer); };
	});

	function actionText(action: 'installed' | 'upgraded' | 'removed'): string {
		return action === 'installed' ? t('action.installed') : action === 'removed' ? t('action.removed') : t('action.upgraded');
	}
</script>

{#snippet fact(label: string, value: string)}
	<div class="grid gap-x-3 py-1 sm:grid-cols-[12rem_minmax(0,1fr)]">
		<dt class="text-ink-2">{label}</dt>
		<dd class="min-w-0 break-words text-ink-0">{value}</dd>
	</div>
{/snippet}

<SlideOver open title={t('detail.title', { name })} onClose={onclose}>
	{#if loadError}
		<Alert tone="warning">
			{t('loadFailed')}
			{#snippet actions()}<Button variant="secondary" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{/if}
	{#if detail}
		<div class="flex flex-wrap items-center gap-2">
			<span class="font-medium text-ink-0">{packageKindText(detail.kind)}</span>
			<Pill tone={packageStatusTone(detail.status)}>{packageStatusText(detail.status)}</Pill>
			{#if detail.status === 'working'}<LoadingState variant="inline" label={packagePhaseText(detail)} />{/if}
			{#if report?.reboot_required}<Pill tone="warning">{t('row.reboot')}</Pill>{/if}
		</div>
		{#if report?.reboot_required && !rebootAllowed}<PackageRebootBlocked {residentId} />{/if}
		{#if detail.error_code}
			<Alert tone={detail.status === 'failed' ? 'danger' : 'warning'}>{packageErrorText(detail.error_code)}</Alert>
		{/if}
		{#each (report?.warnings ?? []).filter(code => detail?.error_code !== `gpu_resident_packages_${code}`) as code (code)}
			<Alert tone="warning">{packageWarningText(code)}</Alert>
		{/each}
		{#if report}
			<dl class="text-sm">
				{#if report.os}{@render fact(t('detail.system'), packageOsText(report.os))}{/if}
				{#if report.kernel}{@render fact(t('detail.kernel'), report.kernel)}{/if}
				{#if report.gpu_before}{@render fact(t('detail.gpuBefore'), gpuStateText(report.gpu_before))}{/if}
				{#if report.gpu}{@render fact(t('detail.gpu'), gpuStateText(report.gpu))}{/if}
			</dl>
		{/if}
		{#if detail.unknown?.length}<Alert tone="warning">{t('detail.unknown', { names: detail.unknown.join(', ') })}</Alert>{/if}
		{#if detail.blocked?.length}<Alert tone="warning">{t('detail.blocked', { names: detail.blocked.join(', ') })}</Alert>{/if}
		<PackageRows label={t('detail.changed')} total={report?.totals?.changed}
			rows={(detail.changed ?? []).map(row => ({ ...row, note: actionText(row.action) }))} />
		<PackageRows label={t('detail.removals')} rows={detail.kind === 'check' ? detail.removals ?? [] : []} />
		<PackageRows label={t('detail.held')} total={report?.totals?.held}
			rows={held.map(row => ({ ...row, note: row.hold === 'system' ? t('hold.system') : t('hold.protected') }))} />
		<PackageRows label={t('detail.pending')} total={report?.totals ? report.totals.pending - report.totals.held : undefined}
			rows={pending.map(row => ({ ...row, note: row.security ? t('detail.security') : undefined }))} />
		<section class="min-w-0" aria-labelledby={`${id}-log`}>
			<h3 id={`${id}-log`} class="text-sm font-medium text-ink-0">{t('detail.log')}</h3>
			{#if detail.log}
				<!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region needs keyboard focus) -->
				<pre class="mt-1 max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-surface-sunken p-3 font-mono text-xs text-ink-1" role="region" aria-labelledby={`${id}-log`} tabindex="0">{detail.log}</pre>
			{:else}
				<p class="mt-1 text-sm text-ink-2">{t('detail.logEmpty')}</p>
			{/if}
		</section>
	{:else if !loadError}
		<LoadingState variant="section" />
	{/if}
</SlideOver>
