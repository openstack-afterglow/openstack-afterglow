<script lang="ts">
  import { t } from '$lib/i18n/ns/network-pages';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
  import SelectionToolbar from '$lib/components/ui/SelectionToolbar.svelte';
  import type { FloatingIp } from '$lib/types/networks';
  import { Alert, Button, ContentSlot } from '$lib/components/ui';

  let {
    floatingIps,
    loading = false, busy = loading, error = '',
    emptyLabel = t('floatingIpCard.empty'),
    hasExternalNetwork,
    selectedIds,
    selectableIds,
    selectionDisabled,
    onToggleSelect,
    onToggleAll,
    onAllocateClick,
  }: {
    floatingIps: FloatingIp[];
    loading?: boolean;
    busy?: boolean;
    error?: string;
    emptyLabel?: string;
    hasExternalNetwork: boolean;
    selectedIds: ReadonlySet<string>;
    selectableIds: ReadonlySet<string>;
    selectionDisabled: boolean;
    onToggleSelect: (id: string) => void;
    onToggleAll: () => void;
    onAllocateClick: () => void;
  } = $props();

  const selectedCount = $derived([...selectableIds].filter((id) => selectedIds.has(id)).length);
  const allSelected = $derived(selectableIds.size > 0 && selectedCount === selectableIds.size);
  const indeterminate = $derived(selectedCount > 0 && !allSelected);
</script>

<div class="bg-surface-base border border-line rounded-lg p-5">
  <div class="flex flex-wrap items-center gap-2 mb-3.5">
    <div class="flex min-w-0 flex-wrap items-center gap-3">
      <div class="text-ink-0 text-[15px] font-semibold">{t('floatingIpCard.title')}</div>
      {#if floatingIps.length > 0}
        <SelectionToolbar
          label={t('floatingIpCard.title')}
          ariaLabel={t('floatingIpCard.selectAll')}
          checked={allSelected}
          indeterminate={indeterminate}
          selectedCount={selectedCount}
          disabled={selectionDisabled || selectableIds.size === 0}
          onToggle={onToggleAll}
        />
      {/if}
    </div>
    <div class="ml-auto flex gap-2">
      <Button variant="secondary" size="sm" onclick={onAllocateClick} disabled={!hasExternalNetwork} title={!hasExternalNetwork ? t('floatingIpCard.noExternal') : t('floatingIpCard.allocate')}>{t('floatingIpCard.allocateButton')}</Button>
    </div>
  </div>
  <ContentSlot {loading} {busy} minBlockSize="3rem" label={t('floatingIpCard.title')}>
  {#if error}<Alert tone="danger">{error}</Alert>{/if}
  {#if floatingIps.length === 0 && !error}
    <div class="text-center py-8 text-ink-2 text-sm">{emptyLabel}</div>
  {:else}
    <div class="motion-stagger divide-y divide-line">
      {#each floatingIps as fip (fip.id)}
        <div
          class="resource-selection-surface px-3 py-3 flex flex-wrap items-center gap-3"
          data-selected={selectedIds.has(fip.id)}
        >
          <SelectionCheckbox
            checked={selectedIds.has(fip.id)}
            disabled={selectionDisabled}
            ariaLabel={t('floatingIpCard.select', { address: fip.floating_ip_address })}
            onclick={() => onToggleSelect(fip.id)}
          />
          <div class="flex-1 min-w-0">
            <div class="font-mono text-[13px] text-ink-0">{fip.floating_ip_address}</div>
            <div class="text-xs text-ink-2 mt-0.5 truncate">
              {fip.fixed_ip_address ? '→ ' + fip.fixed_ip_address : t('floatingIpCard.unassigned')}
            </div>
            {#if fip.management_only}<div class="mt-0.5 text-xs text-ink-2">{t('floatingIpCard.managementOnly')}</div>{/if}
          </div>
          <StatusChip status={fip.status} />
        </div>
      {/each}
    </div>
  {/if}
  </ContentSlot>
</div>
