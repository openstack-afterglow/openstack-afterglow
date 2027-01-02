<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import { t as tr } from '$lib/i18n/ns/database';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { DbBackup } from '$lib/types/database';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t as tc } from '$lib/i18n/ns/common';

	let {
		backups,
		deletingBackup,
		restoringBackup,
		addError,
		creating,
		onAdd,
		onDelete,
		onRestore,
		canMutate = true,
		loadError = '',
		loading = false,
	}: {
		backups: DbBackup[];
		deletingBackup: string | null;
		restoringBackup: string | null;
		addError: string;
		creating: boolean;
		onAdd: (form: { name: string; description: string }) => Promise<boolean>;
		onDelete: (id: string) => Promise<void>;
		onRestore: (id: string) => Promise<void>;
		canMutate?: boolean;
		loadError?: string;
		loading?: boolean;
	} = $props();

	let showForm = $state(false);
	let newBackup = $state({ name: '', description: '' });
	let search = $state('');
	const view = createTableView<DbBackup>({
		rows: () => backups,
		search: () => search,
		searchable: (b) => [b.name, b.id, b.status, b.size, b.created_at, b.description].map((value) => String(value ?? '')),
		locale: intlLocale,
		columns: () => [
			{ key: 'name', label: tr('labels.name'), value: (b) => b.name },
			{ key: 'status', label: tr('labels.status'), value: (b) => b.status },
			{ key: 'size', label: tr('labels.size'), value: (b) => b.size },
			{ key: 'created', label: tr('labels.created'), value: (b) => b.created_at },
		],
	});

	async function handleAdd() {
		const ok = await onAdd({ ...newBackup });
		if (ok) {
			showForm = false;
			newBackup = { name: '', description: '' };
		}
	}
</script>

<div class="bg-surface-base border border-line rounded-xl p-4">
	<div class="flex items-center justify-between mb-3">
		<h2 class="text-sm font-semibold text-ink-0">{tr('labels.backups')}</h2>
		{#if canMutate}
		<button onclick={() => { showForm = !showForm; }}
			class="text-xs text-ink-2 hover:text-ink-0 border border-line-2 hover:border-line-2 px-2 py-1 rounded transition-colors">
			{showForm ? tr('actions.cancel') : tr('actions.createBackup')}
		</button>
		{/if}
	</div>
	{#if showForm && canMutate}
		<div class="bg-surface-sunken rounded-lg p-3 mb-3 space-y-2">
			<input type="text" bind:value={newBackup.name} placeholder="backup-name"
				class="w-full bg-surface-selected border border-line-2 rounded px-3 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm" />
			<input type="text" bind:value={newBackup.description} placeholder={tr('form.description')}
				class="w-full bg-surface-selected border border-line-2 rounded px-3 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm" />
			{#if addError}<p class="text-red-400 text-xs">{addError}</p>{/if}
			<button onclick={handleAdd} disabled={creating || !newBackup.name.trim()}
				class="text-xs bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm px-3 py-1.5 rounded transition-colors">
				{#if creating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.creating')}</span></span>{:else}{tr('actions.backup')}{/if}
			</button>
		</div>
	{/if}
	<div class="mb-3 space-y-3">
		<TableControls {view} id="admin-database-backups-search" label={tc('table.search')} bind:search class={view.rows.length ? 'lg:hidden' : ''} />
	</div>
	{#snippet backupState()}
		{#if loading}
			<LoadingState variant="surface" />
		{:else if loadError}
			<p role="alert" class="text-state-danger-text text-sm">{loadError}</p>
		{:else}
			<div class="text-ink-2 text-xs">{backups.length ? tc('table.noMatches') : tr('backups.empty')}</div>
		{/if}
	{/snippet}
		<ResponsiveTable>
			{#snippet cards()}
				{#if loading || loadError || view.rows.length === 0}{@render backupState()}{/if}
				{#each view.rows as b (b.id)}
					<CompactResourceCard>
						<div class="flex items-start justify-between gap-2"><h3 class="break-all font-medium text-ink-0">{b.name}</h3><StatusChip status={b.status} /></div><p class="text-xs text-ink-2">{b.size === null || b.size === undefined ? '-' : `${b.size} GB`} · {b.created_at?.slice(0, 10) ?? '-'}</p>
						{#snippet actions()}{#if canMutate}<Button variant="secondary" size="sm" disabled={restoringBackup === b.id} onclick={() => onRestore(b.id)}>{#if restoringBackup === b.id}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{restoringBackup === b.id ? tr('state.restoring') : tr('actions.restore')}</Button><Button variant="danger" size="sm" disabled={deletingBackup === b.id} onclick={() => onDelete(b.id)}>{#if deletingBackup === b.id}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{deletingBackup === b.id ? tr('state.deleting') : tr('actions.delete')}</Button>{/if}{/snippet}
						{#snippet details()}<p class="break-all font-mono text-xs text-ink-2">{b.id}</p>{/snippet}
					</CompactResourceCard>
				{/each}
			{/snippet}
		<table class="w-full table-fixed text-sm [overflow-wrap:anywhere]">
			<thead>
				<tr class="text-ink-2 text-xs">
					<TableColumnHeader {view} columnKey="name" />
					<TableColumnHeader {view} columnKey="status" />
					<TableColumnHeader {view} columnKey="size" />
					<TableColumnHeader {view} columnKey="created" />
					<th class="text-right py-2 font-medium">{tr('labels.actions')}</th>
				</tr>
			</thead>
			<tbody>
				{#if loading || loadError || view.rows.length === 0}
					<TablePlaceholderRow colspan={5}>{@render backupState()}</TablePlaceholderRow>
				{/if}
				{#each view.rows as b (b.id)}
					<tr class="border-t border-line/50" in:rowEnter out:rowExit use:rowChanged={b}>
						<td class="py-2 text-ink-0">{b.name}</td>
						<td class="py-2 text-ink-2 text-xs">{b.status}</td>
						<td class="py-2 text-ink-2 text-xs">{b.size == null ? '-' : `${b.size} GB`}</td>
						<td class="py-2 text-ink-2 text-xs">{b.created_at ? b.created_at.slice(0, 10) : '-'}</td>
						<td class="py-2 text-right">
							{#if canMutate}
							<div class="flex flex-wrap justify-end gap-1">
								<button onclick={() => onRestore(b.id)} disabled={restoringBackup === b.id}
									class="text-warm-text hover:text-warm-text-hover disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-action-warm hover:border-action-warm transition-colors">
									{#if restoringBackup === b.id}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.restoring')}</span></span>{:else}{tr('actions.restore')}{/if}
								</button>
								<button onclick={() => onDelete(b.id)} disabled={deletingBackup === b.id}
									class="text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-red-900 hover:border-red-700 transition-colors">
									{#if deletingBackup === b.id}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.deleting')}</span></span>{:else}{tr('actions.delete')}{/if}
								</button>
							</div>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		</ResponsiveTable>
</div>
