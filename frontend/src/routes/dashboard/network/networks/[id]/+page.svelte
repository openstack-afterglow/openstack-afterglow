<script lang="ts">
	import NetworkPorts from '$lib/components/ports/NetworkPorts.svelte';
	import PhysicalPathSection from '$lib/components/physical/PhysicalPathSection.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/network-pages';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { untrack } from 'svelte';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import NetworkTopology from '$lib/components/NetworkTopology.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import type { NetworkDetail, RouterListItem } from '$lib/types/networks';
	import NetworkDetailHeader from '$lib/components/dashboard/networks/NetworkDetailHeader.svelte';
	import NetworkInfoCard from '$lib/components/dashboard/networks/NetworkInfoCard.svelte';
	import SubnetTableSection from '$lib/components/dashboard/networks/SubnetTableSection.svelte';
	import ConnectedRouterTable from '$lib/components/dashboard/networks/ConnectedRouterTable.svelte';
	import { toast } from '$lib/stores/toast';
	import { provideTableViewVisibility } from '$lib/utils/tableView.svelte';

	let network = $state<NetworkDetail | null>(null);
	let loading = $state(true);
	let error = $state('');
	let deleting = $state(false);
	let addingSubnet = $state(false);
	let subnetError = $state('');
	let savingSubnet = $state(false);
	let editSubnetError = $state('');
	let routers = $state<RouterListItem[]>([]);
	let connectingRouter = $state(false);
	const canManageNetwork = $derived(
		!!network && network.project_id === $auth.projectId && !network.is_external,
	);
	const managedRouters = $derived(
		routers.filter((router) => router.project_id && router.project_id === $auth.projectId)
	);

	async function fetchRouters() {
		try {
			routers = await api.get<RouterListItem[]>('/api/v1/routers', $auth.token ?? undefined, $auth.projectId ?? undefined);
		} catch {
			routers = [];
		}
	}

	async function refreshCurrentNetwork(force = false) {
		const id = $page.params.id;
		if (id) await fetchNetwork(id, force);
	}

	const ar = createAutoRefresh(refreshCurrentNetwork, {
		storageKey: 'dashboard-network-network-detail',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 30,
		intervalOptions: [10, 15, 30, 60],
	});

	$effect(() => {
		const id = $page.params.id;
		if (!id || !$auth.token) return;
		untrack(() => {
			fetchNetwork(id);
			fetchRouters();
		});
	});
	async function fetchNetwork(id: string, force = false) {
		if (network?.id !== id) network = null;
		loading = !network;
		error = '';
		try {
			network = await api.get<NetworkDetail>(
				`/api/v1/networks/${id}`,
				$auth.token ?? undefined,
				$auth.projectId ?? undefined, { refresh: force }
			);
		} catch (e) {
			error = e instanceof ApiError ? t('networkDetail.loadFailed', { status: e.status, error: e.message }) : t('networkDetail.serverError');
		} finally {
			loading = false;
		}
	}

	async function deleteNetwork() {
		if (!network) return;
		if (!canManageNetwork) {
			toast.warning(t('networkDetail.onlyOwnedDelete'));
			return;
		}
		if (network.is_external) {
			toast.warning(t('networkDetail.externalDelete'));
			return;
		}
		if (!await confirmDialog(t('networkDetail.deleteConfirm', { name: network.name || network.id }))) return;
		deleting = true;
		try {
			await api.delete(`/api/v1/networks/${network.id}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			goto('/dashboard/network/networks');
		} catch (e) {
			toast.error(t('networkDetail.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			deleting = false;
		}
	}

	async function addSubnet(form: { name: string; cidr: string; gateway: string; dhcp: boolean; routerId?: string }): Promise<boolean> {
		if (!canManageNetwork || !network || !form.cidr.trim()) return false;
		addingSubnet = true;
		subnetError = '';
		try {
			const created = await api.post<{ id: string; gateway_ip: string | null }>(
				`/api/v1/networks/${network.id}/subnets`,
				{
					name: form.name || `${network.name}-subnet`,
					cidr: form.cidr,
					gateway_ip: form.gateway || null,
					enable_dhcp: form.dhcp,
				},
				$auth.token ?? undefined,
				$auth.projectId ?? undefined
			);
			if (form.routerId && managedRouters.some((router) => router.id === form.routerId)) {
				try {
					await api.post(
						`/api/v1/routers/${form.routerId}/interfaces`,
						{ subnet_id: created.id, auto_gateway: !created.gateway_ip },
						$auth.token ?? undefined,
						$auth.projectId ?? undefined
					);
				} catch (re) {
					toast.warning(t('networkDetail.subnetRouterFailed', { error: re instanceof ApiError ? re.message : String(re) }));
				}
			}
			await fetchNetwork(network.id);
			return true;
		} catch (e) {
			subnetError = e instanceof ApiError ? e.message : t('networkDetail.subnetCreateFailed');
			return false;
		} finally {
			addingSubnet = false;
		}
	}

	async function connectRouter(routerId: string, subnetId: string): Promise<boolean> {
		if (!canManageNetwork || !routerId || !subnetId) return false;
		connectingRouter = true;
		try {
			const subnet = network?.subnet_details.find((s) => s.id === subnetId);
			const autoGateway = !subnet?.gateway_ip;
			await api.post(
				`/api/v1/routers/${routerId}/interfaces`,
				{ subnet_id: subnetId, auto_gateway: autoGateway },
				$auth.token ?? undefined,
				$auth.projectId ?? undefined
			);
			toast.success(t('networkDetail.routerConnected'));
			if (network) await fetchNetwork(network.id);
			return true;
		} catch (e) {
			toast.error(t('networkDetail.routerConnectFailed', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			connectingRouter = false;
		}
	}

	async function disconnectRouter(routerId: string, subnetId: string): Promise<boolean> {
		if (!canManageNetwork || !routerId || !subnetId) return false;
		const targetRouter = network?.routers.find((r) => r.id === routerId);
		if (!targetRouter) return false;
		if (!targetRouter.project_id || targetRouter.project_id !== $auth.projectId) {
			toast.warning(t('networkDetail.onlyOwnedDisconnect'));
			return false;
		}
		if (!await confirmDialog(t('networkDetail.disconnectConfirm'))) return false;
		connectingRouter = true;
		try {
			await api.delete(
				`/api/v1/routers/${routerId}/interfaces/${subnetId}`,
				$auth.token ?? undefined,
				$auth.projectId ?? undefined
			);
			toast.success(t('networkDetail.routerDisconnected'));
			if (network) await fetchNetwork(network.id);
			return true;
		} catch (e) {
			toast.error(t('networkDetail.routerDisconnectFailed', { error: e instanceof ApiError ? e.message : String(e) }));
			return false;
		} finally {
			connectingRouter = false;
		}
	}

	async function saveSubnet(subnetId: string, form: { name: string; gateway: string; dhcp: boolean }): Promise<boolean> {
		if (!canManageNetwork) return false;
		editSubnetError = '';
		savingSubnet = true;
		try {
			await api.put(
				`/api/v1/networks/subnets/${subnetId}`,
				{
					name: form.name || null,
					gateway_ip: form.gateway || null,
					enable_dhcp: form.dhcp,
				},
				$auth.token ?? undefined,
				$auth.projectId ?? undefined
			);
			await fetchNetwork(network!.id);
			return true;
		} catch (e) {
			editSubnetError = e instanceof ApiError ? e.message : t('networkDetail.subnetUpdateFailed');
			return false;
		} finally {
			savingSubnet = false;
		}
	}

	async function deleteSubnet(subnetId: string, subnetName: string) {
		if (!canManageNetwork) return;
		if (!await confirmDialog(t('networkDetail.subnetDeleteConfirm', { name: subnetName || subnetId.slice(0, 8) }))) return;
		try {
			await api.delete(
				`/api/v1/networks/subnets/${subnetId}`,
				$auth.token ?? undefined,
				$auth.projectId ?? undefined
			);
			await fetchNetwork(network!.id);
		} catch (e) {
			toast.error(t('networkDetail.subnetDeleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
		}
	}
	provideTableViewVisibility(() => !error && !loading && network?.id === $page.params.id);
</script>

<PageShell>
	<div class="mb-6">
		<a href="/dashboard/network/networks" class="text-ink-2 hover:text-ink-1 text-sm transition-colors">
			{t('networkDetail.back')}
		</a>
	</div>

	{#if error}
		<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm">{error}</div>
	{/if}
	{#if loading && !network}
		<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('networks.title') })} />
	{/if}
	{#if network}
	{#key `${$auth.projectId ?? ''}:${network.id}`}
	<div hidden={Boolean(error) || loading}>
		<NetworkDetailHeader
			{network}
			{deleting}
			refreshing={loading}
			bind:arActive={ar.active}
			bind:arInterval={ar.intervalSeconds}
			arIntervalOptions={ar.intervalOptions}
			onManualRefresh={ar.refresh}
			canManage={canManageNetwork}
			onDelete={deleteNetwork}
		/>
		<NetworkInfoCard {network} />

		<!-- 네트워크 토폴로지 -->
		<div class="bg-surface-base border border-line rounded-lg p-6 mb-4">
			<h2 class="text-sm font-semibold text-ink-2 uppercase tracking-wide mb-4">{t('networkDetail.topology')}</h2>
			<NetworkTopology {network} />
		</div>

		<NetworkPorts {network} />

		<SubnetTableSection
			{network}
			availableRouters={managedRouters}
			canManage={canManageNetwork}
			onAdd={addSubnet}
			onSave={saveSubnet}
			onDelete={deleteSubnet}
			{addingSubnet}
			{savingSubnet}
			addError={subnetError}
			saveError={editSubnetError}
			onClearAddError={() => { subnetError = ''; }}
			onClearSaveError={() => { editSubnetError = ''; }}
		/>

		<ConnectedRouterTable
			routers={network.routers}
			subnets={network.subnet_details}
			availableRouters={managedRouters}
			canManage={canManageNetwork}
			connecting={connectingRouter}
			projectId={$auth.projectId}
			isSystemAdmin={false}
			onConnect={connectRouter}
			onDisconnect={disconnectRouter}
		/>
	</div>
	<PhysicalPathSection kind="network" id={network.id} />
	{/key}
	{/if}
</PageShell>
