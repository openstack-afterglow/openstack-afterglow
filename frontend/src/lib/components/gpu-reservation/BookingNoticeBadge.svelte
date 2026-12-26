<script lang="ts">
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { useBookingNotices } from '$lib/stores/bookingNotices';
	import { Button } from '$lib/components/ui';

	const { visible } = useBookingNotices();
	const count = $derived(new Intl.NumberFormat(intlLocale()).format($visible.length));
</script>

{#if $visible.length}
	<Button href="/dashboard#booking-notices" variant="secondary" size="sm" ariaLabel={t('notice.badge', { count })} title={t('notice.badge', { count })}>
		<svg class="size-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true">
			<circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" stroke-linecap="round" />
		</svg>
		<span>{count}</span>
	</Button>
{/if}
