<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { t as tr } from '$lib/i18n/ns/database';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { DbDatabase } from '$lib/types/database';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t as tc } from '$lib/i18n/ns/common';

	let {
		databases,
		deletingDb,
		addError,
		creating,
		onAdd,
		onDelete,
		canMutate = true,
		loadError = '',
		loading = false,
	}: {
		databases: DbDatabase[];
		deletingDb: string | null;
		addError: string;
		creating: boolean;
		onAdd: (form: { name: string; character_set: string; collate: string }) => Promise<boolean>;
		onDelete: (name: string) => Promise<void>;
		canMutate?: boolean;
		loadError?: string;
		loading?: boolean;
	} = $props();

	let showForm = $state(false);
	let newDb = $state({ name: '', character_set: 'utf8', collate: 'utf8_general_ci' });
	let search = $state('');
	const view = createTableView<DbDatabase>({
		rows: () => databases,
		search: () => search,
		searchable: (db) => [db.name, db.character_set, db.collate],
		locale: intlLocale,
		columns: () => [
			{ key: 'name', label: tr('labels.name'), value: (db) => db.name },
		],
	});

	async function handleAdd() {
		const ok = await onAdd({ ...newDb });
		if (ok) {
			showForm = false;
			newDb = { name: '', character_set: 'utf8', collate: 'utf8_general_ci' };
		}
	}
</script>

<div class="bg-surface-base border border-line rounded-xl p-4 mb-4">
	<div class="flex items-center justify-between mb-3">
		<h2 class="text-sm font-semibold text-ink-0">{tr('labels.databases')}</h2>
		{#if canMutate}
		<button onclick={() => { showForm = !showForm; }}
			class="text-xs text-ink-2 hover:text-ink-0 border border-line-2 hover:border-line-2 px-2 py-1 rounded transition-colors">
			{showForm ? tr('actions.cancel') : tr('actions.add')}
		</button>
		{/if}
	</div>
	{#if showForm && canMutate}
		<div class="bg-surface-sunken rounded-lg p-3 mb-3 space-y-2">
			<input type="text" bind:value={newDb.name} placeholder="database_name"
				class="w-full bg-surface-selected border border-line-2 rounded px-3 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm" />
			{#if addError}<p class="text-red-400 text-xs">{addError}</p>{/if}
			<button onclick={handleAdd} disabled={creating || !newDb.name.trim()}
				class="text-xs bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm px-3 py-1.5 rounded transition-colors">
				{#if creating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.creating')}</span></span>{:else}{tr('actions.create')}{/if}
			</button>
		</div>
	{/if}
	<div class="mb-3 space-y-3">
		<TableControls {view} id="admin-database-databases-search" label={tc('table.search')} bind:search class={view.rows.length ? 'lg:hidden' : ''} />
	</div>
	{#if loadError}<p role="alert" class="text-state-danger-text text-sm">{loadError}</p>{/if}
	{#if loading}
		<LoadingState variant="surface" />
	{:else if view.rows.length === 0 && !loadError}
		<div class="text-ink-2 text-xs">{databases.length ? tc('table.noMatches') : tr('databases.empty')}</div>
	{:else if view.rows.length > 0}
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as db}
					<CompactResourceCard>
						<h3 class="break-all font-medium text-ink-0">{db.name}</h3>
						{#snippet actions()}{#if canMutate}<Button variant="danger" size="sm" disabled={deletingDb === db.name} onclick={() => onDelete(db.name)}>{#if deletingDb === db.name}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{deletingDb === db.name ? tr('state.deleting') : tr('actions.delete')}</Button>{/if}{/snippet}
					</CompactResourceCard>
				{/each}
			{/snippet}
		<div class="space-y-1">
			<div class="flex items-center justify-between gap-3 border-b border-line py-2 text-xs text-ink-2">
				<TableColumnControl {view} columnKey="name" />
				{#if canMutate}<span>{tr('labels.actions')}</span>{/if}
			</div>
			{#each view.rows as db}
				<div class="flex items-center justify-between gap-2 py-1.5 border-b border-line/50">
					<span class="min-w-0 break-all text-ink-0 text-sm font-medium">{db.name}</span>
					{#if canMutate}
					<button onclick={() => onDelete(db.name)} disabled={deletingDb === db.name}
						class="text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-red-900 hover:border-red-700 transition-colors">
						{#if deletingDb === db.name}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.deleting')}</span></span>{:else}{tr('actions.delete')}{/if}
					</button>
					{/if}
				</div>
			{/each}
		</div>
		</ResponsiveTable>
	{/if}
</div>
