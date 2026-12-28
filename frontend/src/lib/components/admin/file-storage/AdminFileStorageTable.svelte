<script lang="ts">
	import type { Snippet } from 'svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import type { AdminFileStorage } from '$lib/types/fileStorage';
	import { projectNames } from '$lib/stores/projectNames';
	import { formatNumber } from '$lib/utils/format';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import { t } from '$lib/i18n/ns/admin-storage';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';

	let {
		placeholder,
		storages,
		view,
		selectedId = null,
		onOpen,
	}: {
		/** Shown in the body and in the card view while there are no rows. */
		placeholder?: Snippet;
		storages: AdminFileStorage[];
		view: TableView<AdminFileStorage>;
		selectedId?: string | null;
		onOpen: (storage: AdminFileStorage) => void;
	} = $props();

	let copiedId = $state<string | null>(null);

	function copyValue(v: string) {
		navigator.clipboard.writeText(v);
		copiedId = v;
		setTimeout(() => { copiedId = null; }, 1500);
	}

	function formatDate(iso: string | null): string {
		if (!iso) return '-';
		return iso.slice(0, 10);
	}
</script>

<ResponsiveTable>
	{#snippet cards()}
		{#if !storages.length}{@render placeholder?.()}{/if}
		{#each storages as fs (fs.id)}
			<CompactResourceCard selected={selectedId === fs.id}>
				<div class="flex items-start justify-between gap-2"><button type="button" class="min-h-11 break-all text-left font-medium text-ink-0" onclick={() => onOpen(fs)}>{fs.name || fs.id.slice(0, 8)}</button><StatusChip status={fs.status} /></div>
				<p class="text-xs text-ink-2">{formatNumber(fs.size)} GB · {fs.share_proto}</p><p class="break-all text-xs text-ink-2">{t('fileTable.column.project')}: {fs.project_id ? ($projectNames.get(fs.project_id) ?? fs.project_id.slice(0, 8)) : '-'}</p>
				{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => onOpen(fs)}>{t('fileTable.details')}</Button>{/snippet}
				{#snippet details()}
					<div class="space-y-2 break-all text-xs text-ink-2">
						<p class="font-mono">{fs.id}</p>
						<p>{t('fileTable.column.type')}: {fs.metadata?.union_type || '-'}</p>
						<p>{t('fileTable.column.createdAt')}: {formatDate(fs.created_at)}</p>
						{#if fs.project_id}<p class="font-mono">{fs.project_id}</p><Button variant="link" size="sm" onclick={() => copyValue(fs.project_id!)}>{copiedId === fs.project_id ? t('fileDetail.copied') : t('fileDetail.copy')}</Button>{/if}
						{#each fs.export_locations ?? [] as path}<p class="font-mono">{path}</p><Button variant="link" size="sm" onclick={() => copyValue(path)}>{copiedId === path ? t('fileDetail.copied') : t('fileDetail.copy')}</Button>{/each}
					</div>
				{/snippet}
			</CompactResourceCard>
		{/each}
	{/snippet}
<div class="overflow-x-auto">
	<table class="w-full text-sm">
		<thead>
			<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
				{#each view.columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}
				<th class="text-left py-2">{t('fileTable.column.actions')}</th>
			</tr>
		</thead>
		<tbody>
			{#if !storages.length}<TablePlaceholderRow colspan={view.columns.length + 1}>{@render placeholder?.()}</TablePlaceholderRow>{/if}
			{#each storages as fs (fs.id)}
				<tr class="border-b border-line/50 text-xs transition-colors {selectedId === fs.id ? 'bg-surface-selected/10' : 'hover:bg-surface-sunken/20'}" in:rowEnter out:rowExit use:rowChanged={fs}>
					<td class="p-0"><button type="button" onclick={() => onOpen(fs)} class="block w-full py-2 pr-4 font-medium text-ink-0 hover:text-warm-text-hover transition-colors text-left" title={fs.name || fs.id}><span class="max-md:block max-md:max-w-[66vw] max-md:truncate">{fs.name || fs.id.slice(0, 8)}</span></button></td>
					<td class="py-2 pr-4"><StatusChip status={fs.status} /></td>
					<td class="py-2 pr-4 text-ink-2">{formatNumber(fs.size)} GB</td>
					<td class="py-2 pr-4">
						<span class="px-1.5 py-0.5 rounded text-xs font-medium {fs.share_proto === 'NFS' ? 'bg-surface-selected/40 text-warm-text' : 'bg-purple-900/40 text-purple-300'}">{fs.share_proto}</span>
					</td>
					<td class="py-2 pr-4 text-ink-2">{fs.metadata?.union_type || '-'}</td>
					<td class="py-2 pr-4">
						{#if fs.project_id}
							<div class="flex items-center gap-1.5">
								<span class="text-ink-2">{$projectNames.get(fs.project_id) ?? fs.project_id.slice(0, 8)}</span>
								<button
									onclick={(e) => { e.stopPropagation(); copyValue(fs.project_id!); }}
									class="text-ink-2 hover:text-ink-2 transition-colors"
									title={fs.project_id}
								>
									{#if copiedId === fs.project_id}
										<svg class="w-3 h-3 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path></svg>
									{:else}
										<svg class="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z"></path></svg>
									{/if}
								</button>
							</div>
						{:else}
							<span class="text-ink-2">-</span>
						{/if}
					</td>
					<td class="py-2 pr-4 text-ink-2">{formatDate(fs.created_at)}</td>
					<td class="py-2 text-ink-2 font-mono">
						{#if fs.export_locations?.length > 0}
							<div class="flex items-center gap-1.5">
								<span class="truncate max-w-[200px]" title={fs.export_locations[0]}>{fs.export_locations[0]}</span>
								<button
									onclick={(e) => { e.stopPropagation(); copyValue(fs.export_locations[0]); }}
									class="text-ink-2 hover:text-ink-2 transition-colors shrink-0"
								>
									{#if copiedId === fs.export_locations[0]}
										<svg class="w-3 h-3 text-green-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path></svg>
									{:else}
										<svg class="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z"></path></svg>
									{/if}
								</button>
							</div>
						{:else}
							<span>-</span>
						{/if}
					</td>
					<td class="py-2">
						<button type="button" onclick={() => onOpen(fs)} class="px-2 py-1 rounded border border-action-warm/40 text-warm-text hover:bg-action-warm-hover/10 hover:text-warm-text-hover transition-colors text-xs font-medium">{t('fileTable.details')}</button>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
</ResponsiveTable>
