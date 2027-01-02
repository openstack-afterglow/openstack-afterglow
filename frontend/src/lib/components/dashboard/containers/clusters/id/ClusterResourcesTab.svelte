<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
  import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
  import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import { t } from '$lib/i18n/ns/containers-shell';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import type { StackResource } from '$lib/types/cluster';
  import { resourceStatusColor } from '$lib/types/cluster';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import { t as tc } from '$lib/i18n/ns/common';
  import type { TableView } from '$lib/utils/tableView.svelte';
  import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';

  let { resources, view, search = $bindable(''), state, onRefresh }: {
    resources: StackResource[]; view: TableView<StackResource>; search?: string; state: { loading: boolean; loaded: boolean; failed: boolean }; onRefresh: () => void;
  } = $props();
</script>

{#snippet tableState()}
	{#if state.loading && !state.loaded}
	<LoadingState variant="section" />
	{:else if resources.length === 0}
	<div class="text-ink-2 text-sm">{t('clusters.resources.unavailable')}</div>
	{:else if view.rows.length === 0}
	<p role="status" class="text-ink-2 text-sm">{tc('table.noMatches')}</p>
	{/if}
{/snippet}

<div class="flex items-center justify-between mb-3">
  <div class="text-sm text-ink-2">{#if state.loaded}<AnimatedNumber value={resources.length} format={(count) => t('clusters.resources.count', { count })} />{/if}</div>
  <button onclick={onRefresh} disabled={state.loading} class="text-xs text-ink-2 hover:text-ink-0 transition-colors">{t('clusters.actions.refresh')}</button>
</div>
<TableControls {view} id="legacy-cluster-resources-search" bind:search class="lg:hidden" />
{#if state.failed && state.loaded}
  <Alert tone="warning">{t('clusters.resources.unavailable')} · {tc('table.lastSuccessfulRead')}</Alert>
{/if}
 <ResponsiveTable>
  {#snippet cards()}
  	{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
   {#each view.rows as r}
    <CompactResourceCard>
     <strong class="text-sm break-all">{r.resource_name}</strong><span class="text-xs {resourceStatusColor(r.resource_status)}">{r.resource_status}</span><p class="text-xs font-mono break-all">{r.resource_type}</p>
     {#snippet details()}<p class="text-xs break-all">{t('clusters.resources.physicalId')}: {r.physical_resource_id || t('clusters.placeholder')}</p>{#if r.resource_status_reason}<p class="text-xs break-all">{r.resource_status_reason}</p>{/if}<p class="text-xs">{t('clusters.resources.createdAt')}: {r.created_at?.slice(0, 16).replace('T', ' ') ?? t('clusters.placeholder')}</p>{/snippet}
    </CompactResourceCard>
   {/each}
  {/snippet}
  <div class="overflow-x-auto">
    <table class="w-full text-sm">
      <thead>
        <tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
          {#each view.columns as column (column.key)}
            <TableColumnHeader {view} columnKey={column.key} />
          {/each}
        </tr>
      </thead>
      <tbody>
        {#if view.rows.length === 0}
        	<TablePlaceholderRow colspan={view.columns.length}>{@render tableState()}</TablePlaceholderRow>
        {/if}
        {#each view.rows as r (r.resource_name)}
          <tr class="border-b border-line/50 text-xs" in:rowEnter out:rowExit use:rowChanged={r}>
            <td class="py-2 pr-4 text-ink-0 font-medium"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={r.resource_name}>{r.resource_name}</span></td>
            <td class="py-2 pr-4 text-ink-2 font-mono text-xs">{r.resource_type}</td>
            <td class="py-2 pr-4 text-ink-2 font-mono text-xs">{r.physical_resource_id?.slice(0, 12) || t('clusters.placeholder')}</td>
            <td class="py-2 pr-4">
              <span class="{resourceStatusColor(r.resource_status)} text-xs">{r.resource_status}</span>
              {#if r.resource_status_reason}
                <div class="text-ink-2 text-xs mt-0.5">{r.resource_status_reason}</div>
              {/if}
            </td>
            <td class="py-2 text-ink-2">{r.created_at?.slice(0, 16).replace('T', ' ') ?? t('clusters.placeholder')}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
 </ResponsiveTable>
