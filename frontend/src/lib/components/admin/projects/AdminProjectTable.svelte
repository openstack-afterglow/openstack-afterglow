<script lang="ts">
	import type { Snippet } from 'svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import type { DirectoryProject as Project } from '$lib/types/adminDirectory';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Pill from '$lib/components/ui/Pill.svelte';

	let {
		placeholder,
		projects,
		view,
		domainName,
		isReadOnly = () => false,
		copiedId,
		onCopyId,
		onEdit,
		onAccess,
		onDelete,
		tourDeleteId = null,
	}: {
		/** Shown in the body and in the card view while there are no rows. */
		placeholder: Snippet;
		projects: Project[];
		view: TableView<Project>;
		domainName: (id: string) => string;
		isReadOnly?: (id: string) => boolean;
		copiedId: string | null;
		onCopyId: (id: string) => void;
		onEdit: (p: Project) => void;
		onAccess: (p: Project) => void;
		onDelete: (p: Project) => void;
		tourDeleteId?: string | null;
	} = $props();
	const quotaHref = (project: Project) => `/admin/quotas?domain=${encodeURIComponent(project.domain_id)}&project=${encodeURIComponent(project.id)}`;
</script>

<ResponsiveTable>
  {#snippet cards()}
		{#if !projects.length}{@render placeholder()}{/if}
    {#each projects as p (p.id)}
      <CompactResourceCard>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <a class="min-w-0 break-words font-medium text-ink-0" href={`/admin/projects/${encodeURIComponent(p.id)}?domain_id=${encodeURIComponent(p.domain_id)}`}>{p.name}</a>
          <Pill tone={p.enabled ? 'success' : 'danger'}>{p.enabled ? t('state.enabled') : t('state.disabled')}</Pill>
        </div>
        <p class="break-words text-sm text-ink-2">{domainName(p.domain_id)}</p>
        <p class="line-clamp-2 text-sm text-ink-2">{p.description || '-'}</p>
        {#snippet actions()}
          {#if !isReadOnly(p.domain_id)}
          <Button variant="secondary" size="sm" onclick={() => onEdit(p)}>{t('actions.edit')}</Button>
          <Button variant="secondary" size="sm" onclick={() => onAccess(p)}>{t('projectTable.permissions')}</Button>
          <Button variant="secondary" size="sm" href={quotaHref(p)}>{t('projectTable.quota')}</Button>
          <Button variant="danger" size="sm" onclick={() => onDelete(p)} dataTour={p.id === tourDeleteId ? 'admin-projects-delete' : undefined}>{t('actions.delete')}</Button>
          {/if}
        {/snippet}
        {#snippet details()}
          <dl class="space-y-2 text-xs">
            <div><dt class="text-ink-2">ID</dt><dd class="break-all font-mono"><Button variant="link" size="sm" onclick={() => onCopyId(p.id)}>{copiedId === p.id ? t('projectTable.copied') : p.id}</Button></dd></div>
            <div><dt class="text-ink-2">{t('form.description')}</dt><dd class="whitespace-pre-wrap break-words">{p.description || '-'}</dd></div>
            <div><dt class="text-ink-2">{t('projectTable.createdAt')}</dt><dd>{p.created_at?.slice(0, 10) ?? '-'}</dd></div>
          </dl>
        {/snippet}
      </CompactResourceCard>
    {/each}
  {/snippet}
<div class="overflow-x-auto">
	<table class="w-full text-sm">
		<thead>
			<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
				<TableColumnHeader {view} columnKey="name" />
				<TableColumnHeader {view} columnKey="domain" />
				<TableColumnHeader {view} columnKey="description" />
				<TableColumnHeader {view} columnKey="status" />
				<TableColumnHeader {view} columnKey="id" />
				<TableColumnHeader {view} columnKey="created" />
				<th class="text-left py-2">{t('projectTable.actions')}</th>
			</tr>
		</thead>
		<tbody>
			{#if !projects.length}<TablePlaceholderRow colspan={7}>{@render placeholder()}</TablePlaceholderRow>{/if}
			{#each projects as p (p.id)}
				<tr class="border-b border-line/50 text-xs hover:bg-surface-sunken/50 transition-colors" in:rowEnter out:rowExit use:rowChanged={p}>
					<td class="py-2 pr-4 text-ink-0">
						<a href={`/admin/projects/${encodeURIComponent(p.id)}?domain_id=${encodeURIComponent(p.domain_id)}`} class="hover:text-warm-text-hover transition-colors max-md:block max-md:max-w-[66vw] max-md:truncate" title={p.name}>{p.name}</a>
					</td>
					<td class="py-2 pr-4 text-ink-2" title={p.domain_id}>{domainName(p.domain_id)}</td>
					<td class="py-2 pr-4 text-ink-2">{p.description || '-'}</td>
					<td class="py-2 pr-4">
						<span class="px-1.5 py-0.5 rounded text-xs font-medium {p.enabled ? 'bg-green-900/30 text-green-400' : 'bg-red-900/30 text-red-400'}">
						{p.enabled ? t('state.enabled') : t('state.disabled')}
						</span>
					</td>
					<td class="py-2 pr-4">
						<button
							onclick={() => onCopyId(p.id)}
							class="text-ink-2 font-mono text-xs hover:text-ink-2 transition-colors"
							title={p.id}
						>
						{copiedId === p.id ? t('projectTable.copied') : p.id.slice(0, 8)}
						</button>
					</td>
					<td class="py-2 pr-4 text-ink-2">{p.created_at?.slice(0, 10) ?? '-'}</td>
					<td class="py-2">
						<div class="flex items-center gap-1">
							{#if !isReadOnly(p.domain_id)}
							<button
								onclick={() => onEdit(p)}
								class="px-2 py-0.5 text-xs bg-surface-selected hover:bg-surface-selected text-ink-2 rounded"
							>{t('actions.edit')}</button>
							<button
								onclick={() => onAccess(p)}
								class="px-2 py-0.5 text-xs bg-surface-selected/40 hover:bg-surface-selected/40 text-warm-text rounded"
							>{t('projectTable.permissions')}</button>
							<a class="inline-flex min-h-8 items-center px-2 text-xs text-ink-1 underline hover:text-ink-0" href={quotaHref(p)}>{t('projectTable.quota')}</a>
							<button
								onclick={() => onDelete(p)}
								data-tour={p.id === tourDeleteId ? 'admin-projects-delete' : undefined}
								class="px-2 py-0.5 text-xs bg-red-900/30 hover:bg-red-900/50 text-red-400 rounded"
							>{t('actions.delete')}</button>
							{/if}
						</div>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
</ResponsiveTable>
