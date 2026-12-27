<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
	import { onDestroy } from 'svelte';
	import type { ExternalMonitoring, GpuReservationSettings } from '$lib/types/gpuReservation';

	let { residentId, status, removalError, monitoring, token, projectId }: {
		residentId: string; status: string; removalError?: string | null; monitoring?: ExternalMonitoring; token: string; projectId: string;
	} = $props();
	let latest = $state<ExternalMonitoring | null>(null);
	let working = $state(false);
	let error = $state(false);
	let disposed = false;
	onDestroy(() => { disposed = true; });
	const current = $derived<ExternalMonitoring>(latest ?? monitoring ?? { state: 'not_installed', reason: null });
	const reason = $derived(removalError?.startsWith('gpu_external_dcgm_') ? removalError.slice('gpu_external_dcgm_'.length) : current.reason);

	$effect(() => {
		if (current.state !== 'queued' || status === 'removing') return;
		const abort = new AbortController();
		const auth = { token, projectId, residentId };
		let reading = false;
		const timer = setInterval(async () => {
			if (reading) return;
			reading = true;
			try {
				const response = await api.get<GpuReservationSettings>('/api/v1/gpu-reservations/settings', auth.token, auth.projectId,
					{ signal: abort.signal, refresh: true });
				const found = response.resident_instances.find(row => row.resident_id === auth.residentId)?.external?.monitoring;
				if (!abort.signal.aborted && found) latest = found;
			} catch { /* Keep the last observed state; do not retry the write. */ }
			finally { reading = false; }
		}, 15_000);
		return () => { abort.abort(); clearInterval(timer); };
	});

	function reasonKey(reason: string) {
		switch (reason) {
			case 'ssh_failed': case 'repo_missing': case 'metrics_unavailable': return `monitoring.reason.${reason}` as const;
			case 'service_conflict': case 'package_conflict': case 'ownership_conflict': return 'monitoring.reason.conflict';
			case 'unsupported_os': case 'prerequisites': return 'monitoring.reason.prerequisites';
			default: return 'monitoring.reason.other';
		}
	}

	async function install(): Promise<void> {
		if (working) return;
		working = true;
		error = false;
		try {
			const response = await api.post<ExternalMonitoring>(`${EXTERNAL_SERVERS}/${encodeURIComponent(residentId)}/monitoring`, {}, token, projectId);
			if (!disposed) latest = response;
		} catch {
			if (!disposed) error = true;
		} finally {
			if (!disposed) working = false;
		}
	}
</script>

<section class="space-y-2" aria-label={t('monitoring.title')}>
	<h3 class="text-sm font-semibold">{t('monitoring.title')}</h3>
	<div role="status">
		<p>{t(`monitoring.${current.state}`)}</p>
		{#if reason}<Alert tone="warning">{t(reasonKey(reason))}</Alert>{/if}
	</div>
	{#if status !== 'removing' && (current.state === 'not_installed' || current.state === 'blocked')}
		<Button variant="secondary" disabled={working} ariaBusy={working} onclick={() => void install()}>{t('monitoring.install')}</Button>
	{/if}
	{#if error}<Alert tone="danger">{t('monitoring.requestError')}</Alert>{/if}
</section>
