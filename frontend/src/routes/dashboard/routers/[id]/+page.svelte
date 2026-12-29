<script lang="ts">
	import RouterPorts from '$lib/components/ports/RouterPorts.svelte';
	import PhysicalPathSection from '$lib/components/physical/PhysicalPathSection.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/network-resources';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { page } from '$app/stores';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { goto } from '$app/navigation';
	import type { RouterDetail } from '$lib/types/router';
	import type { Network } from '$lib/types/networks';
	import RouterDetailHeader from '$lib/components/dashboard/routers/id/RouterDetailHeader.svelte';
	import RouterGatewaySection from '$lib/components/dashboard/routers/id/RouterGatewaySection.svelte';
	import RouterInterfacesSection from '$lib/components/dashboard/routers/id/RouterInterfacesSection.svelte';
	import { toast } from '$lib/stores/toast';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { provideTableViewVisibility } from '$lib/utils/tableView.svelte';

	const id = $derived($page.params.id);

	let router = $state<RouterDetail | null>(null);
	let loading = $state(true);
	let error = $state('');
	let saving = $state(false);
	let availableNetworks = $state<Network[]>([]);
	let externalNetworks = $state<Network[]>([]);

	async function fetchRouter() {
		try {
			router = await api.get<RouterDetail>(`/api/v1/routers/${id}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? e.message : t('router.error.load');
		} finally {
			loading = false;
		}
	}

	async function fetchNetworks() {
		try {
			const nets = await api.get<Network[]>('/api/v1/networks', $auth.token ?? undefined, $auth.projectId ?? undefined);
			availableNetworks = nets.filter(n => !n.is_external);
			externalNetworks = nets.filter(n => n.is_external);
		} catch {
			// 무시
		}
	}

	$effect(() => {
		if ($auth.projectId) {
			fetchRouter();
			fetchNetworks();
		}
	});

	async function deleteRouter() {
		if (!await confirmDialog(t('router.confirm.delete', { name: router?.name || id }))) return;
		saving = true;
		try {
			await api.delete(`/api/v1/routers/${id}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			goto('/dashboard');
		} catch (e) {
			toast.error(t('router.error.delete', { error: e instanceof ApiError ? e.message : String(e) }));
			saving = false;
		}
	}

	async function addInterface(subnetId: string): Promise<boolean> {
		saving = true;
		try {
			await api.post(`/api/v1/routers/${id}/interfaces`, { subnet_id: subnetId }, $auth.token ?? undefined, $auth.projectId ?? undefined);
			await fetchRouter();
			return true;
		} catch (e) {
			toast.error(t('router.error.addInterface', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			saving = false;
		}
	}

	async function removeInterface(subnetId: string): Promise<void> {
		if (!await confirmDialog(t('router.confirm.removeInterface'))) return;
		saving = true;
		try {
			await api.delete(`/api/v1/routers/${id}/interfaces/${subnetId}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			await fetchRouter();
		} catch (e) {
			toast.error(t('router.error.removeInterface', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			saving = false;
		}
	}

	async function setGateway(externalNetworkId: string): Promise<boolean> {
		saving = true;
		try {
			await api.post(`/api/v1/routers/${id}/gateway`, { external_network_id: externalNetworkId }, $auth.token ?? undefined, $auth.projectId ?? undefined);
			await fetchRouter();
			return true;
		} catch (e) {
			toast.error(t('router.error.setGateway', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			saving = false;
		}
	}

	async function removeGateway(): Promise<void> {
		if (!await confirmDialog(t('router.confirm.removeGateway'))) return;
		saving = true;
		try {
			await api.delete(`/api/v1/routers/${id}/gateway`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			await fetchRouter();
		} catch (e) {
			toast.error(t('router.error.removeGateway', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			saving = false;
		}
	}
	provideTableViewVisibility(() => !error && !loading && router?.id === id);
</script>

<!-- loading은 첫 조회에만 켜지므로 섹션 진입은 최초 도착에서만 재생된다. -->
<PageShell class="motion-stagger text-ink-1">
	{#if error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>
	{/if}
	{#if loading && !router}
		<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('router.header.title') })} />
	{/if}
	{#if router}
	{#key `${$auth.projectId ?? ''}:${router.id}`}
	<div hidden={Boolean(error) || loading}>
		<RouterDetailHeader
			{router}
			{saving}
			onDelete={deleteRouter}
			onBack={() => goto('/dashboard')}
		/>
		<RouterGatewaySection
			{router}
			{externalNetworks}
			{saving}
			onSet={setGateway}
			onRemove={removeGateway}
		/>
		<RouterPorts {router} />
		<RouterInterfacesSection
			{router}
			{availableNetworks}
			{saving}
			token={$auth.token ?? undefined}
			projectId={$auth.projectId ?? undefined}
			onAdd={addInterface}
			onRemove={removeInterface}
		/>
	</div>
		{#if id}<PhysicalPathSection kind="router" {id} />{/if}
	{/key}
	{/if}
</PageShell>
