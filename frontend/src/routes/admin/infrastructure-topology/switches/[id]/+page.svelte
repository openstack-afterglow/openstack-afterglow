<script lang="ts">
	import { page } from '$app/state';
	import SwitchDetail from '$lib/components/physical/SwitchDetail.svelte';

	const switchId = $derived(page.params.id ?? '');
</script>

{#key switchId}<SwitchDetail {switchId} />{/key}
