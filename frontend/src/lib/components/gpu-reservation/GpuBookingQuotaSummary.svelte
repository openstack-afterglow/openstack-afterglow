<script lang="ts">
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import type { BookingQuotaUsage } from '$lib/types/gpuReservation';
	import { quotaBlockedText, quotaUsageText } from '$lib/utils/gpuBookingQuota';

	let { quota }: { quota: BookingQuotaUsage | null } = $props();
	const blocked = $derived(quota ? quotaBlockedText(quota) : undefined);
</script>

<div class="rounded-md border border-line bg-surface-base px-3 py-2 text-sm text-ink-2" aria-live="polite">
	{#if quota}
		<p class="font-medium text-ink-0">{quotaUsageText(quota.used, quota.limit)}</p>
		{#if blocked}<p class="mt-1 text-state-warning-text">{blocked}</p>{/if}
	{:else}
		<p>{t('quota.unavailable')}</p>
	{/if}
</div>
