<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-leave';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import type { ResidentManagement } from '$lib/types/gpuReservation';
	import type { DisconnectStatus } from '$lib/types/residentLeave';
	import { disconnectPosition, reportLines } from '$lib/utils/residentLeave';
	import { residentErrorText } from '$lib/utils/residentStatus';

	/**
	 * How far the end of the management is, and its result, which is there after the resident is gone too.
	 * Renders nothing when there is none. Mount it for managers of the domain only.
	 */
	let { residentId, management, token, projectId, onended, onclose }: {
		residentId: string;
		management?: ResidentManagement;
		token: string;
		projectId: string;
		onended?: () => void;
		onclose?: () => void;
	} = $props();
	const POLL_MS = 5000;
	let status = $state.raw<DisconnectStatus | null>(null);

	$effect(() => {
		const path = `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/disconnect/status`;
		const request = new AbortController();
		const options = { signal: request.signal, refresh: true };
		const login = [token, projectId] as const;
		let timer: ReturnType<typeof setTimeout> | undefined;
		let ran = false;
		status = null;
		async function read(): Promise<void> {
			try {
				const next = await api.get<DisconnectStatus>(path, ...login, options);
				if (request.signal.aborted) return;
				status = next;
				if (next.state !== 'running') {
					if (ran) untrack(() => onended?.());
					return;
				}
				ran = true;
			} catch {
				// Without an answer the last one stays. Nothing is shown for something that never was.
				if (request.signal.aborted || !ran) return;
			}
			timer = setTimeout(() => void read(), POLL_MS);
		}
		untrack(() => void read());
		return () => {
			request.abort();
			clearTimeout(timer);
		};
	});

	const position = $derived(disconnectPosition(status?.step, management));
	const lines = $derived(status?.report ? reportLines(status.report, !status.guest_cleanup_unverified) : null);
	const headline = $derived.by(() => {
		if (!status) return '';
		const { name } = status;
		return status.server_missing ? t('result.serverMissing', { name }) : status.abandoned ? t('abandon.done', { name }) : t('result.done', { name });
	});
</script>

{#snippet list(title: string, rows: string[])}
	{#if rows.length}
		<h3 class="mt-3 font-medium">{title}</h3>
		<ul class="mt-1 list-disc space-y-1 ps-5">
			{#each rows as row (row)}<li class="break-words">{row}</li>{/each}
		</ul>
	{/if}
{/snippet}

{#if status?.state === 'running'}
	<Alert tone={status.error_code ? 'warning' : 'info'} title={t('status.disconnecting')}>
		{#if position}<p>{to('list.step', { current: position.index, total: position.total, step: position.label })}</p>{/if}
		{#if status.error_code}<p class="mt-1">{residentErrorText(status.error_code)}</p>{/if}
	</Alert>
{:else if status?.state === 'done'}
	<Alert tone={status.abandoned || status.cloud_left || status.guest_cleanup_unverified ? 'warning' : 'success'}>
		<p class="break-words">{headline}</p>
		{#if status.guest_cleanup_unverified}<p class="mt-2">{t('result.guestUnverified')}</p>{/if}
		{#if status.cloud_left}<p class="mt-2">{t('result.cloudLeft')}</p>{/if}
		{#if lines && !status.abandoned}
			{@render list(t('result.removed'), lines.removed)}
			{@render list(t('result.kept'), lines.kept)}
			{#if status.report?.logins?.length}<p class="mt-3 break-words">{t('result.logins', { accounts: status.report.logins.join(', ') })}</p>{/if}
		{/if}
		{#snippet actions()}{#if onclose}<Button size="sm" variant="secondary" onclick={onclose}>{tc('actions.close')}</Button>{/if}{/snippet}
	</Alert>
{/if}
