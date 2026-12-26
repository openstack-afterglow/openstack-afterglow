<script lang="ts">
	import { page } from '$app/stores';
	import GpuResidentDetail from '$lib/components/gpu-reservation/GpuResidentDetail.svelte';
</script>

{#key $page.params.id}
	<GpuResidentDetail residentId={$page.params.id ?? ''} />
{/key}
