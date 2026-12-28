<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { Group } from '$lib/types/adminGroup';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';

	let { groups, view, domainName, openId, members, placeholder, onToggleMembers, onEdit, onDelete, tourDeleteId = null }: {
		groups: Group[];
		view: TableView<Group>;
		domainName: (id: string) => string;
		/** The group whose members are open, below its row. */
		openId: string | null;
		members: Snippet<[Group]>;
		/** Shown in the body and in the card view while there are no rows. */
		placeholder: Snippet;
		onToggleMembers: (group: Group) => void;
		onEdit: (group: Group) => void;
		onDelete: (group: Group) => void;
		/** The group this page just created; only it carries the guided-tour delete anchor. */
		tourDeleteId?: string | null;
	} = $props();

	const columnCount = $derived(view.columns.length + 1);
	const created = (group: Group) => group.created_at ? new Date(group.created_at).toLocaleDateString(intlLocale(), { timeZone: 'UTC' }) : t('groupCard.unknownDate');
</script>

{#snippet groupActions(group: Group)}
	<Button variant={openId === group.id ? 'primary' : 'secondary'} size="sm" ariaExpanded={openId === group.id} onclick={() => onToggleMembers(group)}>{t('groupCard.members')}</Button>
	<Button variant="secondary" size="sm" onclick={() => onEdit(group)}>{t('actions.edit')}</Button>
	<Button variant="danger-outline" size="sm" onclick={() => onDelete(group)} dataTour={group.id === tourDeleteId ? 'admin-groups-delete' : undefined}>{t('actions.delete')}</Button>
{/snippet}

<ResponsiveTable>
	{#snippet cards()}
		{#if !groups.length}{@render placeholder()}{/if}
		{#each groups as group (group.id)}
			<CompactResourceCard>
				<p class="break-words text-sm font-medium text-ink-0">{group.name}</p>
				<p class="break-words text-sm text-ink-2">{domainName(group.domain_id)}</p>
				{#if group.description}<p class="line-clamp-2 break-words text-sm text-ink-2">{group.description}</p>{/if}
				{#snippet actions()}{@render groupActions(group)}{/snippet}
				{#snippet details()}<p class="break-all font-mono text-xs text-ink-2">{group.id}</p><p class="mt-1 text-xs tabular-nums text-ink-2">{t('groupCard.createdAt', { date: created(group) })}</p>{/snippet}
			</CompactResourceCard>
			{#if openId === group.id}<div class="rounded-lg border border-line bg-surface-base p-4">{@render members(group)}</div>{/if}
		{/each}
	{/snippet}
	<TableShell>
		<table>
			<thead><tr>
				{#each view.columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}
				<th>{t('projectTable.actions')}</th>
			</tr></thead>
			<tbody>
				{#if !groups.length}<TablePlaceholderRow colspan={columnCount}>{@render placeholder()}</TablePlaceholderRow>{/if}
				{#each groups as group (group.id)}
					<tr>
						<td class="max-w-72 break-words text-ink-0">{group.name}</td>
						<td class="max-w-56 break-words" title={group.domain_id}>{domainName(group.domain_id)}</td>
						<td class="max-w-80"><span class="line-clamp-2 break-words text-ink-2" title={group.description}>{group.description || '-'}</span></td>
						<td class="font-mono text-xs text-ink-2" title={group.id}>{group.id.slice(0, 8)}</td>
						<td class="tabular-nums text-ink-2">{created(group)}</td>
						<td><div class="flex items-center gap-1">{@render groupActions(group)}</div></td>
					</tr>
					{#if openId === group.id}<tr><td colspan={columnCount} class="bg-surface-sunken/50"><div class="max-w-4xl whitespace-normal py-3">{@render members(group)}</div></td></tr>{/if}
				{/each}
			</tbody>
		</table>
	</TableShell>
</ResponsiveTable>
