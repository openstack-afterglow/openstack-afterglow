<script lang="ts">
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import type { BookingQuotaUsage } from '$lib/types/gpuReservation';
	import { quotaBlockedText, quotaCompactText, quotaLevel, quotaUsageText } from '$lib/utils/gpuBookingQuota';

	// `detail` also prints why no more bookings can be made, for places with room for it.
	let { quota, detail = false }: { quota: BookingQuotaUsage | null; detail?: boolean } = $props();
	const blocked = $derived(quota ? quotaBlockedText(quota) : undefined);
	const level = $derived(quota ? quotaLevel(quota) : 'normal');
</script>

<div class="min-w-0 text-xs tabular-nums" data-quota-level={level} aria-live="polite">
	{#if quota}
		<p
			class={level === 'full' ? 'font-semibold text-state-danger-text' : level === 'near' ? 'font-medium text-state-warning-text' : 'text-ink-2'}
			title={[quotaUsageText(quota.used, quota.limit), blocked].filter(Boolean).join(' ')}
		>
			{#if level !== 'normal'}<span aria-hidden="true">{level === 'full' ? '⛔' : '⚠'}</span>{/if}
			{quotaCompactText(quota)}
		</p>
		{#if blocked}<p class={detail ? 'mt-1 text-ink-1' : 'sr-only'}>{blocked}</p>{/if}
	{:else}
		<p class="text-ink-2">{t('quota.unavailable')}</p>
	{/if}
</div>
