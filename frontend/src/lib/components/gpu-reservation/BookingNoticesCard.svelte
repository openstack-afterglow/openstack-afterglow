<script lang="ts">
	import { tick } from 'svelte';
	import { Card } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { useBookingNotices } from '$lib/stores/bookingNotices';
	import BookingNoticeItem from './BookingNoticeItem.svelte';

	const { visible, dismiss } = useBookingNotices();
	let heading = $state<HTMLHeadingElement>();

	async function dismissAndFocus(id: string) {
		dismiss(id);
		await tick();
		(heading ?? document.getElementById('main-content'))?.focus({ preventScroll: true });
	}
</script>

{#if $visible.length}
	<section id="booking-notices" aria-labelledby="booking-notices-title" class="scroll-mt-[calc(var(--app-header-height)+1rem)]">
		<Card>
			<h2 bind:this={heading} id="booking-notices-title" tabindex="-1" class="mb-3 text-base font-semibold focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)]">{t('notice.title')}</h2>
			<ul role="list" class="divide-y divide-line-2">
				{#each $visible as booking (booking.reservation_id)}
					<BookingNoticeItem {booking} ondismiss={() => void dismissAndFocus(booking.reservation_id)} />
				{/each}
			</ul>
		</Card>
	</section>
{/if}
