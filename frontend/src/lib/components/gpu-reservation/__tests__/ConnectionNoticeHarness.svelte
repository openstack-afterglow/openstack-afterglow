<script lang="ts">
	import { untrack } from 'svelte';
	import { createBookingNotices, provideBookingNotices } from '$lib/stores/bookingNotices';
	import GpuConnectionNotice from '../GpuConnectionNotice.svelte';

	let { feed }: { feed: ReturnType<typeof createBookingNotices> } = $props();
	provideBookingNotices(untrack(() => feed));
</script>

<GpuConnectionNotice />
