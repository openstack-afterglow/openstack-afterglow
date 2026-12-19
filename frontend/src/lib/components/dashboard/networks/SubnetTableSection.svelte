<script lang="ts">
	import { t } from '$lib/i18n/ns/network-resources';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import type { NetworkDetail, RouterListItem } from '$lib/types/networks';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import { t as tc } from '$lib/i18n/ns/common';

	let {
		network,
		availableRouters = [],
		onAdd,
		onSave,
		onDelete,
		addingSubnet,
		savingSubnet,
		addError,
		saveError,
		onClearAddError,
		onClearSaveError,
		canManage,
	}: {
		network: NetworkDetail;
		availableRouters?: RouterListItem[];
		onAdd: (form: { name: string; cidr: string; gateway: string; dhcp: boolean; routerId?: string }) => Promise<boolean>;
		onSave: (subnetId: string, form: { name: string; gateway: string; dhcp: boolean }) => Promise<boolean>;
		onDelete: (subnetId: string, subnetName: string) => Promise<void>;
		addingSubnet: boolean;
		savingSubnet: boolean;
		addError: string;
		saveError: string;
		onClearAddError: () => void;
		onClearSaveError: () => void;
		canManage: boolean;
	} = $props();
	const columns = (): TableColumn<NetworkDetail['subnet_details'][number]>[] => [
		{ key: 'name', label: t('network.labels.name'), value: row => row.name },
		{ key: 'cidr', label: 'CIDR', value: row => row.cidr },
		{ key: 'gateway', label: t('network.labels.gateway'), value: row => row.gateway_ip },
		{ key: 'dhcp', label: 'DHCP', value: row => row.dhcp_enabled, format: value => t(value === true ? 'network.state.enabled' : 'network.state.disabled') },
		{ key: 'routers', label: t('network.routers.title'), value: row => (network.routers ?? []).filter(router => router.connected_subnet_ids.includes(row.id)).map(router => router.name || router.id).join(', ') || null, filterValues: row => { const ids = (network.routers ?? []).filter(router => router.connected_subnet_ids.includes(row.id)).map(router => router.id); return ids.length ? ids : [null]; }, format: value => network.routers?.find(router => router.id === value)?.name || String(value ?? '—') },
	];
	const view = createTableView({ rows: () => network.subnet_details, columns });

	let showSubnetForm = $state(false);
	let subnetForm = $state({ name: '', cidr: '10.0.0.0/24', gateway: '', dhcp: true, routerId: '' });
	let editingSubnetId = $state<string | null>(null);
	let editSubnetForm = $state({ name: '', gateway: '', dhcp: true });

	function startEditSubnet(subnet: { id: string; name: string; gateway_ip: string | null; dhcp_enabled: boolean }) {
		editingSubnetId = subnet.id;
		editSubnetForm = {
			name: subnet.name || '',
			gateway: subnet.gateway_ip ?? '',
			dhcp: subnet.dhcp_enabled,
		};
		onClearSaveError();
	}

	async function handleAdd() {
		const ok = await onAdd(subnetForm);
		if (ok) {
			showSubnetForm = false;
			onClearAddError();
			subnetForm = { name: '', cidr: '10.0.0.0/24', gateway: '', dhcp: true, routerId: '' };
		}
	}

	async function handleSave() {
		if (!editingSubnetId) return;
		const ok = await onSave(editingSubnetId, editSubnetForm);
		if (ok) editingSubnetId = null;
	}
</script>

{#snippet tableState()}
	{#if network.subnet_details.length === 0}
		<p class="text-sm text-ink-2">{t('network.subnets.emptyLabel')}</p>
	{:else}
		<p class="text-sm text-ink-2">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

<div class="bg-surface-base border border-line rounded-lg p-6 mb-4">
	<div class="flex items-center justify-between mb-4">
		<h2 class="text-sm font-semibold text-ink-2 uppercase tracking-wide">{t('network.subnets.title')}</h2>
		{#if canManage}
			<button
				onclick={() => { showSubnetForm = !showSubnetForm; onClearAddError(); }}
				class="text-xs text-warm-text hover:text-warm-text-hover transition-colors"
			>
				{showSubnetForm ? t('network.actions.close') : t('network.subnets.addToggle')}
			</button>
		{/if}
	</div>

	{#if showSubnetForm}
		<div class="motion-enter mb-4 bg-surface-sunken rounded-lg p-4 space-y-3">
			<div class="grid grid-cols-2 gap-3">
				<div>
					<label class="block text-xs text-ink-2 mb-1">{t('network.subnets.optionalName')}
						<input
							bind:value={subnetForm.name}
							type="text"
							placeholder={t('network.subnets.namePlaceholder')}
							class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1"
						/>
					</label>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1">CIDR
						<input
							bind:value={subnetForm.cidr}
							type="text"
							placeholder="10.0.0.0/24"
							class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm font-mono focus:outline-none focus:border-action-warm mt-1"
						/>
					</label>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1">{t('network.subnets.optionalGateway')}
						<input
							bind:value={subnetForm.gateway}
							type="text"
							placeholder="10.0.0.1"
							class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm font-mono focus:outline-none focus:border-action-warm mt-1"
						/>
					</label>
				</div>
				<div class="flex items-end pb-1.5">
					<label class="flex items-center gap-2 text-sm text-ink-2">
						<input type="checkbox" bind:checked={subnetForm.dhcp} class="rounded border-line-2" />
						{t('network.subnets.enableDhcp')}
					</label>
				</div>
				{#if availableRouters.length > 0}
					<div class="col-span-2">
						<label class="block text-xs text-ink-2 mb-1">{t('network.subnets.optionalRouter')}
							<select
								bind:value={subnetForm.routerId}
								class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1"
							>
								<option value="">{t('network.subnets.noRouter')}</option>
								{#each availableRouters as r}
									<option value={r.id}>{r.name || r.id.slice(0, 12)}</option>
								{/each}
							</select>
						</label>
					</div>
				{/if}
			</div>
			{#if addError}
				<p class="text-red-400 text-xs">{addError}</p>
			{/if}
			<div class="flex justify-end">
				<button
					onclick={handleAdd}
					disabled={addingSubnet}
					aria-busy={addingSubnet}
					class="inline-flex items-center gap-1.5 text-sm px-4 py-1.5 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected text-action-on-warm rounded transition-colors"
				>
					{#if addingSubnet}<LoadingState variant="control" label="" />{/if}{addingSubnet ? t('network.subnets.adding') : t('network.subnets.add')}
				</button>
			</div>
		</div>
	{/if}

	<TableViewControls {view} class={network.subnet_details.length ? 'lg:hidden' : ''} />
		<ResponsiveTable embedded>
			{#snippet cards()}
				{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
				{#each view.rows as subnet (subnet.id)}
					{@const connected = (network.routers || []).filter((router) => router.connected_subnet_ids.includes(subnet.id))}
					<CompactResourceCard>
						{#if editingSubnetId === subnet.id}
							<label class="text-xs text-ink-2">{t('network.labels.name')}<input class="w-full mt-1 min-h-11 rounded border border-line bg-surface-sunken px-2 text-ink-0" bind:value={editSubnetForm.name} /></label>
							<label class="text-xs text-ink-2">{t('network.labels.gateway')}<input class="w-full mt-1 min-h-11 rounded border border-line bg-surface-sunken px-2 text-ink-0" bind:value={editSubnetForm.gateway} placeholder={subnet.gateway_ip ?? t('network.state.none')} /></label>
							<label class="flex min-h-11 items-center gap-2"><input type="checkbox" bind:checked={editSubnetForm.dhcp} />{t('network.subnets.enableDhcp')}</label>
							{#if saveError}<p class="text-state-danger-text" role="alert">{saveError}</p>{/if}
						{:else}
							<p class="font-medium">{subnet.name || '-'}</p><p class="font-mono">{subnet.cidr}</p>
							<dl><div><dt>{t('network.labels.gateway')}</dt><dd>{subnet.gateway_ip ?? '-'}</dd></div><div><dt>DHCP</dt><dd>{subnet.dhcp_enabled ? t('network.state.enabled') : t('network.state.disabled')}</dd></div></dl>
						{/if}
						{#snippet details()}<dl><div><dt>{t('network.labels.id')}</dt><dd>{subnet.id}</dd></div><div><dt>{t('network.routers.title')}</dt><dd>{connected.map((router) => router.name || router.id.slice(0, 8)).join(', ') || '-'}</dd></div></dl>{/snippet}
						{#snippet actions()}
							{#if editingSubnetId === subnet.id}
								<button class="text-ink-2" onclick={() => { editingSubnetId = null; }}>{t('network.actions.cancel')}</button><button class="text-warm-text" disabled={savingSubnet} aria-busy={savingSubnet} onclick={handleSave}>{#if savingSubnet}<LoadingState variant="control" label="" />{/if}{savingSubnet ? t('network.actions.saving') : t('network.actions.save')}</button>
							{:else if canManage}
								<button class="text-warm-text" onclick={() => startEditSubnet(subnet)}>{t('network.actions.edit')}</button><button class="text-state-danger-text" onclick={() => onDelete(subnet.id, subnet.name)}>{t('network.actions.delete')}</button>
							{/if}
						{/snippet}
					</CompactResourceCard>
				{/each}
			{/snippet}
		<div class="overflow-x-auto">
		<table class="w-full text-sm">
			<thead>
				<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
					<TableColumnHeader {view} columnKey="name" />
					<TableColumnHeader {view} columnKey="cidr" />
					<TableColumnHeader {view} columnKey="gateway" />
					<TableColumnHeader {view} columnKey="dhcp" />
					<TableColumnHeader {view} columnKey="routers" />
					{#if canManage}
						<th class="text-right py-2">{t('network.labels.actions')}</th>
					{/if}
				</tr>
			</thead>
			<tbody>
				{#if view.rows.length === 0}
					<TablePlaceholderRow colspan={canManage ? 6 : 5}>{@render tableState()}</TablePlaceholderRow>
				{/if}
				{#each view.rows as subnet (subnet.id)}
					{@const connected = (network.routers || []).filter((r) => r.connected_subnet_ids.includes(subnet.id))}
					<tr class="border-b border-line/50">
						{#if editingSubnetId === subnet.id}
							<td colspan={canManage ? 6 : 5} class="py-3">
								<div class="bg-surface-sunken rounded-lg p-4 space-y-3">
									<div class="grid grid-cols-2 gap-3">
										<div>
											<label class="block text-xs text-ink-2 mb-1">{t('network.labels.name')}
												<input
													bind:value={editSubnetForm.name}
													type="text"
													class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1"
												/>
											</label>
										</div>
										<div>
											<label class="block text-xs text-ink-2 mb-1">{t('network.labels.gateway')}
												<input
													bind:value={editSubnetForm.gateway}
													type="text"
													placeholder={subnet.gateway_ip ?? t('network.state.none')}
													class="w-full bg-surface-selected border border-line-2 rounded px-2.5 py-1.5 text-ink-0 text-sm font-mono focus:outline-none focus:border-action-warm mt-1"
												/>
											</label>
										</div>
										<div class="flex items-center">
											<label class="flex items-center gap-2 text-sm text-ink-2">
												<input type="checkbox" bind:checked={editSubnetForm.dhcp} class="rounded border-line-2" />
												{t('network.subnets.enableDhcp')}
											</label>
										</div>
									</div>
									{#if saveError}
										<p class="text-red-400 text-xs">{saveError}</p>
									{/if}
									<div class="flex justify-end gap-2">
										<button
											onclick={() => { editingSubnetId = null; }}
											class="text-xs text-ink-2 hover:text-ink-1 px-3 py-1.5 transition-colors"
										>{t('network.actions.cancel')}</button>
										<button
											onclick={handleSave}
											disabled={savingSubnet}
											aria-busy={savingSubnet}
											class="inline-flex items-center gap-1.5 text-xs px-4 py-1.5 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected text-action-on-warm rounded transition-colors"
										>{#if savingSubnet}<LoadingState variant="control" label="" />{/if}{savingSubnet ? t('network.actions.saving') : t('network.actions.save')}</button>
									</div>
								</div>
							</td>
						{:else}
							<td class="py-2 pr-6 text-ink-2"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={subnet.name || subnet.id}>{subnet.name || '-'}</span></td>
							<td class="py-2 pr-6 text-ink-2 font-mono text-xs">{subnet.cidr}</td>
							<td class="py-2 pr-6 text-ink-2 font-mono text-xs">{subnet.gateway_ip ?? '-'}</td>
							<td class="py-2 pr-4">
								{#if subnet.dhcp_enabled}
									<span class="px-1.5 py-0.5 bg-green-900/30 text-green-400 rounded text-xs">{t('network.state.enabled')}</span>
								{:else}
									<span class="text-ink-2 text-xs">-</span>
								{/if}
							</td>
							<td class="py-2 pr-6 text-ink-2 text-xs">
								{#if connected.length > 0}
									<div class="flex flex-wrap gap-1">
										{#each connected as r}
											<span class="px-1.5 py-0.5 rounded text-xs bg-surface-selected/50 border border-line text-ink-1">
												{r.name || r.id.slice(0, 8)}
											</span>
										{/each}
									</div>
								{:else}
									<span class="text-ink-3">-</span>
								{/if}
							</td>
							{#if canManage}
								<td class="py-2 text-right">
									<div class="flex items-center justify-end gap-1">
										<button
											onclick={() => startEditSubnet(subnet)}
											class="text-xs text-warm-text hover:text-warm-text-hover px-2 py-1 border border-action-warm hover:border-action-warm rounded transition-colors"
										>{t('network.actions.edit')}</button>
										<button
											onclick={() => onDelete(subnet.id, subnet.name)}
											class="text-xs text-red-400 hover:text-red-300 px-2 py-1 border border-red-900 hover:border-red-700 rounded transition-colors"
										>{t('network.actions.delete')}</button>
									</div>
								</td>
							{/if}
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
		</div>
		</ResponsiveTable>
</div>
