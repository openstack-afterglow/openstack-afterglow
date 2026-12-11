<script lang="ts">
	import { t } from '$lib/i18n/ns/network-resources';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import type { SubnetDetail } from '$lib/types/networks';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';

	let {
		subnets,
		networkName,
		allowAdd,
		addingSubnet,
		addError,
		onAdd,
	}: {
		subnets: SubnetDetail[];
		networkName: string;
		allowAdd: boolean;
		addingSubnet: boolean;
		addError: string;
		onAdd: (form: { name: string; cidr: string; gateway: string; dhcp: boolean }) => Promise<boolean>;
	} = $props();
	const columns = (): TableColumn<SubnetDetail>[] => [
		{ key: 'name', label: t('network.labels.name'), value: row => row.name },
		{ key: 'cidr', label: 'CIDR', value: row => row.cidr },
		{ key: 'gateway', label: t('network.labels.gateway'), value: row => row.gateway_ip },
		{ key: 'dhcp', label: 'DHCP', value: row => row.dhcp_enabled, format: value => t(value === true ? 'network.state.enabled' : 'network.state.disabled') },
	];
	const view = createTableView({ rows: () => subnets, columns });

	let showSubnetForm = $state(false);
	let subnetForm = $state({ name: '', cidr: '10.0.0.0/24', gateway: '', dhcp: true });

	async function handleAdd() {
		const ok = await onAdd(subnetForm);
		if (ok) {
			showSubnetForm = false;
			subnetForm = { name: '', cidr: '10.0.0.0/24', gateway: '', dhcp: true };
		}
	}
</script>

{#snippet tableState()}
	{#if subnets.length === 0}
		<p class="text-sm text-ink-2">{t('network.subnets.emptyLabel')}</p>
	{:else}
		<p class="text-sm text-ink-2">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

<div class="bg-surface-base border border-line rounded-lg p-6 mb-4">
	<div class="flex items-center justify-between mb-4">
		<h2 class="text-sm font-semibold text-ink-2 uppercase tracking-wide">{t('network.subnets.title')}</h2>
		{#if allowAdd}
			<button
				onclick={() => { showSubnetForm = !showSubnetForm; }}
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

	<TableViewControls {view} class={subnets.length ? 'lg:hidden' : ''} />
		<ResponsiveTable>
			{#snippet cards()}
				{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
				{#each view.rows as subnet (subnet.id)}
					<CompactResourceCard>
						<p class="font-medium">{subnet.name || '-'}</p><p class="font-mono">{subnet.cidr}</p>
						<dl><div><dt>{t('network.labels.gateway')}</dt><dd>{subnet.gateway_ip ?? '-'}</dd></div><div><dt>DHCP</dt><dd>{subnet.dhcp_enabled ? t('network.state.enabled') : t('network.state.disabled')}</dd></div></dl>
					</CompactResourceCard>
				{/each}
			{/snippet}
		<table class="w-full text-sm">
			<thead>
				<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
					<TableColumnHeader {view} columnKey="name" />
					<TableColumnHeader {view} columnKey="cidr" />
					<TableColumnHeader {view} columnKey="gateway" />
					<TableColumnHeader {view} columnKey="dhcp" />
				</tr>
			</thead>
			<tbody>
				{#if view.rows.length === 0}
					<TablePlaceholderRow colspan={4}>{@render tableState()}</TablePlaceholderRow>
				{/if}
				{#each view.rows as subnet (subnet.id)}
					<tr class="border-b border-line/50" in:rowEnter out:rowExit use:rowChanged={subnet}>
						<td class="py-2 pr-6 text-ink-2">{subnet.name || '-'}</td>
						<td class="py-2 pr-6 text-ink-2 font-mono text-xs">{subnet.cidr}</td>
						<td class="py-2 pr-6 text-ink-2 font-mono text-xs">{subnet.gateway_ip ?? '-'}</td>
						<td class="py-2">
							{#if subnet.dhcp_enabled}
								<span class="px-1.5 py-0.5 bg-green-900/30 text-green-400 rounded text-xs">{t('network.state.enabled')}</span>
							{:else}
								<span class="text-ink-2 text-xs">-</span>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		</ResponsiveTable>
</div>
