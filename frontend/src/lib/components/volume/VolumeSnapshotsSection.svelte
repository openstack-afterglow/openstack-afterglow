<script lang="ts">
 import { untrack } from 'svelte';
 import { authDisplayContext } from '$lib/stores/authDisplayContext';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import type { VolumeSnapshot } from '$lib/types/volume';
 import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
 import TableControls from '$lib/components/ui/TableControls.svelte';

  import { t } from '$lib/i18n/ns/volume';
  import { useVolumeDetailController, statusColor } from '$lib/stores/volumeDetailController.svelte';
  import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { formatStorage } from '$lib/utils/format';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';

  const s = useVolumeDetailController();
 const searchId = $props.id();
 const columns = $derived<TableColumn<VolumeSnapshot>[]>([
  { key: 'name', label: t('snapshotsTable.name'), value: row => row.name, searchText: row => [row.id] },
  { key: 'status', label: t('snapshotsTable.status'), value: row => row.status },
  { key: 'size', label: t('snapshotsTable.size'), value: row => row.size },
 ]);
 const view = createTableView({ locale: intlLocale, rows: () => s.snapshots, columns: () => columns});
 let viewOwner = '';
 $effect(() => authDisplayContext.subscribe(({ key }) => {
  if (viewOwner === key) return;
  viewOwner = key;
  untrack(() => { view.reset(); });
 }));
</script>

<div class="mb-4">
  <div class="flex items-center justify-between mb-2">
    <h3 class="text-xs text-ink-2 uppercase tracking-wide">{t('snapshotsSection.title')}</h3>
    <button
      onclick={() => { s.showSnapshotForm = !s.showSnapshotForm; }}
      class="text-warm-text hover:text-warm-text-hover text-xs transition-colors"
    >{t('snapshotsSection.createSnapshot')}</button>
  </div>

  {#if s.showSnapshotForm}
    <div class="bg-surface-base border border-line-2 rounded-lg p-3 mb-3 space-y-2">
      <input
        bind:value={s.snapshotName}
        type="text"
        placeholder={t('snapshotsSection.namePlaceholder')}
        class="w-full bg-surface-sunken border border-line-2 rounded px-2 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm"
      />
      <input
        bind:value={s.snapshotDesc}
        type="text"
        placeholder={t('snapshotsSection.descriptionPlaceholder')}
        class="w-full bg-surface-sunken border border-line-2 rounded px-2 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm"
      />
      {#if s.snapshotError}<p class="text-xs text-red-400">{s.snapshotError}</p>{/if}
      <div class="flex gap-2 justify-end">
        <button onclick={() => s.cancelSnapshot()} class="text-xs text-ink-2 hover:text-ink-0 transition-colors">{t('snapshotsSection.cancel')}</button>
        <Button onclick={() => s.createSnapshot()} disabled={s.creatingSnapshot || !s.snapshotName.trim()} size="sm">
          {#if s.creatingSnapshot}<LoadingState variant="control" label="" />{/if}{s.creatingSnapshot ? t('snapshotsSection.creating') : t('snapshotsSection.create')}
        </Button>
      </div>
    </div>
  {/if}

<TableControls {view} compact />
{#if s.snapshots.length > 0 && view.rows.length === 0}<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>{/if}
  {#if s.snapshotsReadError}<p role="status" class="mb-2 break-words text-xs text-state-warning-text">{s.snapshotsReadError}</p>{/if}
  {#if s.snapshotsLoading && !s.snapshotsKnown}
    <div class="rounded-lg border border-line p-3"><LoadingState variant="section" /></div>
  {:else if s.snapshotsKnown && s.snapshots.length === 0}
    <p class="text-xs text-ink-2">{t('snapshotsSection.empty')}</p>
  {:else if s.snapshotsKnown}
    <ResponsiveTable>
      {#snippet cards()}
        {#each view.rows as snap (snap.id)}
          <CompactResourceCard>
            <div class="flex items-start justify-between gap-2 min-w-0">
              <span class="min-w-0 font-medium break-all">{snap.name || snap.id.slice(0, 8)}</span>
              <StatusChip status={snap.status} />
            </div>
            <dl><div><dt>{t('snapshotsTable.size')}</dt><dd>{formatStorage(snap.size)}</dd></div></dl>
            {#snippet details()}<p class="font-mono break-all">{snap.id}</p>{/snippet}
            {#snippet actions()}
              <Button variant="danger-outline" size="sm" onclick={() => s.deleteSnapshot(snap.id, snap.name)} disabled={s.deletingSnapshot === snap.id}>
                {#if s.deletingSnapshot === snap.id}<LoadingState variant="control" label="" />{t('snapshotListTable.deleting')}{:else}{t('snapshotsSection.delete')}{/if}
              </Button>
            {/snippet}
          </CompactResourceCard>
        {/each}
      {/snippet}
    <div class="space-y-1">
      {#each view.rows as snap}
        <div class="bg-surface-base rounded-lg border border-line-2 px-3 py-2 flex items-center justify-between text-xs">
          <div>
            <span class="text-ink-0 font-medium">{snap.name || snap.id.slice(0, 8)}</span>
            <span class="text-ink-2 ml-2">{formatStorage(snap.size)}</span>
            <span class="ml-2 px-1.5 py-0.5 rounded text-xs {statusColor[snap.status] ?? 'text-ink-2 bg-surface-sunken'}">{snap.status}</span>
          </div>
          <button
            onclick={() => s.deleteSnapshot(snap.id, snap.name)}
            disabled={s.deletingSnapshot === snap.id}
            class="inline-flex items-center gap-1.5 text-state-danger-text hover:opacity-80 disabled:text-ink-3 transition-colors ml-2"
          >{#if s.deletingSnapshot === snap.id}<LoadingState variant="control" label="" />{t('snapshotListTable.deleting')}{:else}{t('snapshotsSection.delete')}{/if}</button>
        </div>
      {/each}
    </div>
    </ResponsiveTable>
  {/if}
</div>
