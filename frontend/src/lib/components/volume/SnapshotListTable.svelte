<script lang="ts">
	import { t as tl } from '$lib/i18n/ns/common';
 import type { Snippet } from 'svelte';
 import { rowChanged, rowEnter, rowExit, rowReflow } from '$lib/utils/rowMotion';
 import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
	import { t } from '$lib/i18n/ns/volume';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import ActionMenu from '$lib/components/ui/ActionMenu.svelte';
	import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';

	interface Snapshot {
		id: string;
		name: string;
		status: string;
		volume_id: string;
		size: number;
		description: string;
		created_at: string | null;
	}

	let {
		placeholder,
		snapshots,
		loading = false,
		view,
		deleting,
		openSnapshotActionMenu,
		selectedIds,
		selectableIds,
		selectionDisabled,
		onToggleSelect,
		onToggleAll,
		onActionMenuOpen,
		onActionMenuClose,
		onDelete,
	}: {
		loading?: boolean;
		/** Shown in the body while there are no rows. */
		placeholder?: Snippet;
		snapshots: Snapshot[];
		view: TableView<Snapshot>;
		deleting: string | null;
		openSnapshotActionMenu: string | null;
		selectedIds: ReadonlySet<string>;
		selectableIds: ReadonlySet<string>;
		selectionDisabled: boolean;
		onToggleSelect: (id: string) => void;
		onToggleAll: () => void;
		onActionMenuOpen: (id: string) => void;
		onActionMenuClose: () => void;
		onDelete: (id: string, name: string) => void;
	} = $props();
	const selectedSelectableCount = $derived([...selectedIds].filter((id) => selectableIds.has(id)).length);
	const snapshotGridClass = 'grid min-w-[68rem] grid-cols-[32px_minmax(220px,1.6fr)_minmax(200px,1.2fr)_112px_160px_136px_56px] gap-2';
</script>

{#snippet snapshotActions(snap: Snapshot)}
	<ActionMenu open={openSnapshotActionMenu === snap.id} ariaLabel={t('snapshotListTable.snapshotActions', { name: snap.name || snap.id })} onopen={() => onActionMenuOpen(snap.id)} onclose={onActionMenuClose}>
		<button onclick={() => { onActionMenuClose(); onDelete(snap.id, snap.name); }} disabled={deleting === snap.id} class="w-full text-left px-3 py-1.5 text-[13px] text-state-danger-text hover:bg-surface-sunken disabled:opacity-40 disabled:cursor-not-allowed transition-colors flex items-center gap-2">
			{#if deleting === snap.id}
				<LoadingState variant="control" label="" />
			{:else}
				<svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" /></svg>
			{/if}
			{deleting === snap.id ? t('snapshotListTable.deleting') : t('snapshotListTable.delete')}
		</button>
	</ActionMenu>
{/snippet}

	<ResponsiveTable>
		{#snippet cards()}
			<div class="responsive-card-toolbar">
				<SelectionCheckbox checked={selectableIds.size > 0 && selectedSelectableCount === selectableIds.size} indeterminate={selectedSelectableCount > 0 && selectedSelectableCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotListTable.selectAll')} />
				<span class="text-xs text-ink-2">{t('snapshotListTable.selectAll')}</span>
			</div>
			{#if !snapshots.length}<div class="col-span-full">{@render placeholder?.()}</div>{/if}
			{#each snapshots as snap (snap.id)}
				<CompactResourceCard selected={selectedIds.has(snap.id)}>
					<div class="flex items-start gap-2 min-w-0">
						<SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotListTable.selectSnapshot', { name: snap.name || snap.id })} />
						<span class="font-medium min-w-0 flex-1 break-all">{snap.name || snap.id.slice(0, 12)}</span>
						<StatusChip status={snap.status} />
					</div>
					{#if deleting === snap.id}<span class="inline-flex items-center gap-1 text-xs text-state-danger-text"><LoadingState variant="control" label="" />{t('snapshotListTable.deleting')}</span>{/if}
					<dl>
						<div><dt>{t('snapshotListTable.size')}</dt><dd>{snap.size} GB</dd></div>
						<div><dt>{t('snapshotListTable.sourceVolume')}</dt><dd class="font-mono break-all">{snap.volume_id.slice(0, 12)}…</dd></div>
					</dl>
					{#snippet details()}
						<p class="font-mono break-all">{snap.id}</p>
						<dl>
							<div><dt>{t('snapshotListTable.sourceVolume')}</dt><dd class="font-mono break-all">{snap.volume_id}</dd></div>
							<div><dt>{t('snapshotListTable.created')}</dt><dd>{snap.created_at ? new Date(snap.created_at).toLocaleString(intlLocale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—'}</dd></div>
						</dl>
					{/snippet}
					{#snippet actions()}{@render snapshotActions(snap)}{/snippet}
				</CompactResourceCard>
			{:else}
	{#if loading && !placeholder}<CompactResourceCard><LoadingState variant="section" label={tl('state.loadingNamed', { name: t('snapshotsPage.title') })} /></CompactResourceCard>{/if}
{/each}
		{/snippet}
	<div class="motion-stagger min-w-0 max-w-full bg-[#0B1220] border border-line rounded-lg overflow-x-auto" role="region" tabindex="0" aria-label={t('snapshotsPage.title')}>
		<div class="{snapshotGridClass} px-4 py-2.5 border-b border-line text-xs uppercase tracking-wider text-ink-2 font-medium">
			<div><SelectionCheckbox checked={selectableIds.size > 0 && selectedSelectableCount === selectableIds.size} indeterminate={selectedSelectableCount > 0 && selectedSelectableCount < selectableIds.size} disabled={selectionDisabled || selectableIds.size === 0} onclick={onToggleAll} ariaLabel={t('snapshotListTable.selectAll')} /></div>
			<div><TableColumnControl {view} columnKey="name" /></div>
			<div><TableColumnControl {view} columnKey="volume" /></div>
			<div><TableColumnControl {view} columnKey="size" /></div>
			<div><TableColumnControl {view} columnKey="created" /></div>
			<div><TableColumnControl {view} columnKey="status" /></div>
			<div></div>
		</div>
		{#if !snapshots.length}{@render placeholder?.()}{/if}
		{#each snapshots as snap (snap.id)}
			<div class="resource-selection-surface {snapshotGridClass} px-4 py-3 text-[13px] items-center border-b border-line hover:bg-surface-sunken/30 transition-colors last:border-b-0" data-selected={selectedIds.has(snap.id)} in:rowEnter out:rowExit animate:rowReflow use:rowChanged={snap}>
				<div><SelectionCheckbox checked={selectedIds.has(snap.id)} disabled={selectionDisabled} onclick={() => onToggleSelect(snap.id)} ariaLabel={t('snapshotListTable.selectSnapshot', { name: snap.name || snap.id })} /></div>
				<div class="min-w-0">
					<div class="text-ink-0 font-medium truncate">{snap.name || snap.id.slice(0, 12)}</div>
					<div class="text-xs text-ink-2 font-mono truncate">{snap.id.slice(0, 8)}…</div>
				</div>
				<div class="text-ink-2 font-mono text-xs truncate">{snap.volume_id.slice(0, 12)}…</div>
				<div class="text-ink-2 font-mono text-xs">{snap.size} GB</div>
				<div class="text-ink-2 text-xs">
					{snap.created_at ? new Date(snap.created_at).toLocaleString(intlLocale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—'}
				</div>
				<div class="flex flex-col items-start gap-1">
					<StatusChip status={snap.status} />
					{#if deleting === snap.id}<span class="inline-flex items-center gap-1 text-xs text-state-danger-text"><LoadingState variant="control" label="" />{t('snapshotListTable.deleting')}</span>{/if}
				</div>
				<div class="flex justify-end" role="none">
					{@render snapshotActions(snap)}
				</div>
			</div>
		{:else}
	{#if loading && !placeholder}<LoadingState variant="table" columns={7} label={tl('state.loadingNamed', { name: t('snapshotsPage.title') })} />{/if}
{/each}
	</div>
	</ResponsiveTable>
