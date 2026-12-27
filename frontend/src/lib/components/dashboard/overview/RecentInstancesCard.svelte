<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import ContentSlot from '$lib/components/ui/ContentSlot.svelte';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { t as tc } from '$lib/i18n/ns/common';
	import type { Snippet } from 'svelte';
	import type { DashboardRecentInstance } from '$lib/types/compute';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import { CompactResourceCard, ResponsiveTable, TableLoadingRow, TableShell } from '$lib/components/ui';
	import { consumerInstanceFlavorLabel } from '$lib/utils/flavorDisplay';

	let {
		instances,
		pending,
		error,
		loaded = false,
		emptyContent,
	}: {
		instances: DashboardRecentInstance[];
		pending: boolean;
		error: string | null;
		loaded?: boolean;
		emptyContent?: Snippet;
	} = $props();

	function getFirstIp(instance: DashboardRecentInstance): string {
		return instance.ip_addresses?.[0]?.addr ?? '—';
	}
	let search = $state('');
	const columns = $derived<TableColumn<DashboardRecentInstance>[]>([
		{ key: 'name', label: t('recentInstances.name'), value: row => row.name },
		{ key: 'status', label: t('recentInstances.status'), value: row => row.status },
		{ key: 'ip', label: 'IP', value: row => row.ip_addresses?.[0]?.addr },
		{ key: 'flavor', label: t('recentInstances.flavor'), value: consumerInstanceFlavorLabel },
	]);
	const view = createTableView({ rows: () => instances, columns: () => columns, search: () => search });
</script>

{#snippet tableState()}
	{#if error && !loaded && instances.length === 0}
		<Alert tone="danger"><span>{t('recentInstances.loadFailed')}</span></Alert>
	{:else if instances.length === 0}
		{#if error}<Alert tone="danger" class="mb-3"><span>{t('recentInstances.loadFailed')}</span></Alert>{/if}
		{#if emptyContent}{@render emptyContent()}{:else}<p class="py-2 text-sm text-ink-2">{t('recentInstances.empty')}</p>{/if}
	{:else}
		{#if error}<Alert tone="danger" class="mb-3"><span>{t('recentInstances.loadFailed')}</span></Alert>{/if}
		<p class="py-3 text-sm text-ink-2">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

<Card padding="lg">
	<div class="flex items-center mb-3.5">
		<div class="text-[var(--color-ink-0)] text-[15px] font-semibold">{t('recentInstances.title')}</div>
		<a href="/dashboard/compute/instances" class="ml-auto text-[13px] text-[var(--color-ink-2)] hover:text-[var(--color-ink-0)] transition-colors">{t('recentInstances.viewAll')}</a>
	</div>

	<TableControls {view} id="recent-instance-search" bind:search class="lg:hidden" />
	{#if error && instances.length > 0 && view.rows.length > 0}
		<Alert tone="danger" class="mb-3">
			<span>{t('recentInstances.loadFailed')}</span>
		</Alert>
	{/if}

		<ResponsiveTable embedded class="mt-3">
			{#snippet cards()}
				{#if view.rows.length === 0}<div class="col-span-full"><ContentSlot loading={pending && !loaded} minBlockSize="4.5rem" label={tc('state.loadingNamed', { name: t('recentInstances.title') })}>{@render tableState()}</ContentSlot></div>{/if}
				{#each view.rows as instance (instance.id)}
					<CompactResourceCard>
						<a class="font-medium text-ink-0 hover:underline" href="/dashboard/instances/{encodeURIComponent(instance.id)}">{instance.name}</a>
						<StatusChip status={instance.status} kind="server" />
						<dl class="flex flex-wrap gap-x-5 gap-y-1 text-sm text-ink-2"><div><dt>IP</dt><dd class="tabular-nums">{getFirstIp(instance)}</dd></div><div><dt>{t('recentInstances.flavor')}</dt><dd>{consumerInstanceFlavorLabel(instance)}</dd></div></dl>
					</CompactResourceCard>
				{/each}
			{/snippet}
			<TableShell><table>
				<thead><tr>{#each columns as column}<TableColumnHeader {view} columnKey={column.key} />{/each}</tr></thead>
				<tbody aria-busy={pending && !loaded}>
					{#if pending && !loaded}
						<TableLoadingRow colspan={columns.length} label={tc('state.loadingNamed', { name: t('recentInstances.title') })} />
					{:else if view.rows.length === 0}
						<TablePlaceholderRow colspan={columns.length}>{@render tableState()}</TablePlaceholderRow>
					{/if}
{#each view.rows as instance (instance.id)}<tr><td><a class="font-medium text-ink-0 hover:underline" href="/dashboard/instances/{encodeURIComponent(instance.id)}">{instance.name}</a></td><td><StatusChip status={instance.status} kind="server" /></td><td class="tabular-nums">{getFirstIp(instance)}</td><td>{consumerInstanceFlavorLabel(instance)}</td></tr>{/each}</tbody>
			</table></TableShell>
		</ResponsiveTable>
</Card>

