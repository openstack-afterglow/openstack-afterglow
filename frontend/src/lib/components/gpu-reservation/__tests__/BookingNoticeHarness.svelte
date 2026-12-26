<script lang="ts">
	import { untrack } from 'svelte';
	import { createBookingNotices, provideBookingNotices } from '$lib/stores/bookingNotices';
	import BookingNoticeBadge from '../BookingNoticeBadge.svelte';
	import BookingNoticesCard from '../BookingNoticesCard.svelte';

	let { feed }: { feed: ReturnType<typeof createBookingNotices> } = $props();
	provideBookingNotices(untrack(() => feed));
</script>

<BookingNoticeBadge />
<main id="main-content" tabindex="-1"><BookingNoticesCard /></main>
