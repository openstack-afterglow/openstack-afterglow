<script lang="ts">
	import { Alert } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import type { GpuReservation, SessionEndProcess, SessionEndReport } from '$lib/types/gpuReservation';
	let { status, report }: { status?: GpuReservation['session_end_status']; report?: SessionEndReport | null } = $props();
</script>

{#snippet processes(label: string, rows: SessionEndProcess[])}
	<p class="font-medium">{label}</p>
	{#if rows.length}
		<ul class="list-disc ps-5">
			{#each rows as row}<li><code>{row.name} ({row.pid})</code></li>{/each}
		</ul>
	{:else}
		<p>—</p>
	{/if}
{/snippet}

{#if status === 'checking'}
	<Alert tone="warning">{t('sessionEnd.checking')}</Alert>
{:else if status === 'login_open'}
	<p class="text-sm text-ink-2">{t('sessionEnd.login_open')}</p>
{:else if status === 'ended'}
	<p class="text-sm text-ink-2">{t('sessionEnd.ended')}</p>
{/if}
{#if report}
	<details class="space-y-2 break-words text-sm text-ink-2">
		<summary class="cursor-pointer rounded focus-visible:outline focus-visible:outline-2">{t('sessionEnd.report')}</summary>
		{#if report.issues.length}
			<ul class="list-disc ps-5">
				{#each report.issues as issue}<li>{t(`sessionEnd.${issue}`)}</li>{/each}
			</ul>
		{/if}
		{#if report.rootless === 'stopped'}<p>{t('sessionEnd.rootless_stopped')}</p>{/if}
		{@render processes(t('sessionEnd.found'), report.found)}
		{@render processes(t('sessionEnd.cleared'), report.cleared)}
		{@render processes(t('sessionEnd.remaining', { count: report.remaining_count }), report.remaining)}
	</details>
{/if}
