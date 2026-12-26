<script lang="ts">
	import { onMount } from 'svelte';
	import DashboardLayout from '../dashboard/+layout.svelte';
	import AdminLayout from '../admin/+layout.svelte';
	import K3sCloudShellOverlay from '$lib/components/k3s/K3sCloudShellOverlay.svelte';
	import { createK3sClusterDetailController, provideK3sClusterDetailController } from '$lib/stores/k3sClusterDetailController.svelte';

	let { admin = false }: { admin?: boolean } = $props();
	const Layout = $derived(admin ? AdminLayout : DashboardLayout);
	const controller = createK3sClusterDetailController({
		clusterId: () => 'cluster',
		token: () => 'synthetic-token',
		projectId: () => 'project',
		userId: () => 'synthetic-user',
		adminMode: () => admin,
	});
	provideK3sClusterDetailController(controller);
	onMount(() => {
		void controller.loadCluster();
	});
</script>

<Layout>
	{#if controller.cluster}
		<K3sCloudShellOverlay />
	{/if}
</Layout>
