<script lang="ts">
	import RouterPorts from '$lib/components/ports/RouterPorts.svelte';
	import PhysicalPathSection from '$lib/components/physical/PhysicalPathSection.svelte';
	import { t } from '$lib/i18n/ns/network-resources';
	import { auth } from '$lib/stores/auth';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { createRouterDetailController, provideRouterDetailController } from '$lib/stores/routerDetailController.svelte';
	import RouterDetailHeader from '$lib/components/router/RouterDetailHeader.svelte';
	import RouterInfoSection from '$lib/components/router/RouterInfoSection.svelte';
	import RouterGatewaySection from '$lib/components/router/RouterGatewaySection.svelte';
	import RouterInterfacesSection from '$lib/components/router/RouterInterfacesSection.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

	interface Props {
		routerId: string;
		onClose?: () => void;
		onDeleted?: () => void;
		/** True only for the router a tutorial just created; anchors its delete button. */
		highlightDelete?: boolean;
	}

	let { routerId, onClose, onDeleted, highlightDelete = false }: Props = $props();

	const s = createRouterDetailController({
		routerId: () => routerId,
		token: () => $auth.token ?? undefined,
		projectId: () => $auth.projectId ?? undefined,
		isSystemAdmin: () => $auth.isSystemAdmin,
		onDeleted: () => onDeleted?.(),
		onClose: () => onClose?.(),
	});
	provideRouterDetailController(s);

	const ar = createAutoRefresh((force) => s.fetchRouter(force), {
		storageKey: 'router-detail-panel',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 30,
		intervalOptions: [10, 15, 30, 60],
	});

	$effect(() => {
		if (routerId && $auth.projectId) {
			s.fetchRouter();
			s.fetchNetworks();
		}
	});
</script>

<div class="flex min-h-full flex-col text-ink-1 {s.loading && !s.router ? '' : 'p-6'}">
	<RouterDetailHeader {ar} {onClose} {routerId} />

	{#if s.loading && !s.router}
		<LoadingState variant="surface" label={t('router.loading')} />
	{:else if s.error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{s.error}</div>
	{:else if s.router}
		<RouterInfoSection {highlightDelete} />
		<RouterGatewaySection />
		<RouterPorts router={s.router} />
		<RouterInterfacesSection />
		<PhysicalPathSection kind="router" id={routerId} />
	{/if}
</div>
