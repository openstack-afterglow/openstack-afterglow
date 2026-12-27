<script lang="ts">
	import { page } from '$app/state';
	import GpuResidentSettings from '$lib/components/gpu-reservation/GpuResidentSettings.svelte';
</script>

{#key page.params.id}
	<GpuResidentSettings residentId={page.params.id ?? ''} />
{/key}
