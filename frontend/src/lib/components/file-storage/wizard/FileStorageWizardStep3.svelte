<script lang="ts">
 import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import { untrack } from 'svelte';
 import { authDisplayContext } from '$lib/stores/authDisplayContext';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import type { AccessRule } from '$lib/stores/fileStorageWizardStore.svelte';
 import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
 import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
 import RegexSearch from '$lib/components/ui/RegexSearch.svelte';

	import { useFsWizard } from '$lib/stores/fileStorageWizardStore.svelte';
	import { t } from '$lib/i18n/ns/file-storage';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { Alert, Button, ResponsiveTable, CompactResourceCard, StatusChip } from '$lib/components/ui';

	const s = useFsWizard();
 let search = $state('');
 const searchId = $props.id();
 const columns = $derived<TableColumn<AccessRule>[]>([
  { key: 'target', label: t('accessRules.target'), value: row => row.access_to },
  { key: 'level', label: t('wizard.access.permission'), value: row => row.access_level },
  { key: 'status', label: t('wizard.access.status'), value: row => row.state },
 ]);
 const view = createTableView({ locale: intlLocale,rows: () => s.accessRules, columns: () => columns, search: () => search, searchable: row => [row.id, row.access_to, row.access_level, row.state].map(value => String(value ?? ''))});
 let viewOwner = '';
 $effect(() => authDisplayContext.subscribe(({ key }) => {
  if (viewOwner === key) return;
  viewOwner = key;
  untrack(() => { search = ''; view.reset(); });
 }));
</script>

{#snippet tableState()}
	{#if s.accessRules.length === 0}
		<p class="text-xs text-ink-2 mb-4">{t('wizard.access.empty')}</p>
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>
	{/if}
{/snippet}

<div class="flex items-center gap-2 mb-4">
	<span class="motion-pop w-5 h-5 rounded-full border border-[var(--color-state-success)] bg-[color-mix(in_oklab,var(--color-state-success)_14%,transparent)] flex items-center justify-center text-[var(--color-state-success-text)]" aria-hidden="true">
		<svg class="w-3 h-3" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
			<path class="motion-draw" pathLength="1" d="M3.5 8.5l3 3 6-7" />
		</svg>
	</span>
	<h2 class="text-base font-semibold text-ink-0">{t('wizard.access.created', { name: s.createdFs!.name })}</h2>
</div>

{#if s.createdFs!.export_locations && s.createdFs!.export_locations.length > 0}
	<div class="bg-surface-sunken border border-line-2 rounded-lg px-3 py-2.5 mb-4">
		<p class="text-xs text-ink-2 mb-1">{t('wizard.access.exportLocation')}</p>
		<div class="flex items-center gap-2">
			<code class="text-xs text-green-300 font-mono flex-1 truncate">{s.createdFs!.export_locations[0]}</code>
			<button onclick={() => s.copyExport(s.createdFs!.export_locations[0], s.createdFs!.id)}
				class="shrink-0 text-ink-2 hover:text-ink-2 text-xs px-2 py-1 rounded border border-line-2 transition-colors">
				{s.copiedExport === s.createdFs!.id ? t('wizard.actions.copied') : t('wizard.actions.copy')}
			</button>
		</div>
	</div>
{/if}

<div class="mb-4">
	<p class="text-xs text-ink-2 uppercase tracking-wide mb-3">{t('wizard.access.addRule')}</p>
	<div class="flex flex-wrap gap-2 items-end">
		<div class="min-w-0 flex-1 basis-40">
			<label class="block text-xs text-ink-2 mb-1">
				{s.createdFs!.share_proto === 'NFS' ? 'IP / CIDR' : 'CephX ID'}
				<input bind:value={s.ruleForm.access_to} type="text"
					placeholder={t('wizard.access.targetPlaceholder', { example: s.createdFs!.share_proto === 'NFS' ? '192.168.1.0/24' : 'my-client' })}
					class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1 font-mono" />
			</label>
		</div>
		<div>
			<label class="block text-xs text-ink-2 mb-1">{t('wizard.access.permission')}
				<select bind:value={s.ruleForm.access_level}
					class="bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1">
					<option value="rw">{t('wizard.access.readWrite')}</option>
					<option value="ro">{t('wizard.access.readOnly')}</option>
				</select>
			</label>
		</div>
		<Button variant="accent" class="whitespace-nowrap mb-[1px]" onclick={s.addAccessRule} disabled={s.addingRule || !s.ruleForm.access_to.trim()} ariaBusy={s.addingRule}>
			{#if s.addingRule}<LoadingState variant="control" label="" />{t('wizard.actions.adding')}{:else}{t('wizard.actions.add')}{/if}
		</Button>
	</div>
	{#if s.ruleError}<Alert tone="danger" class="mt-2">{s.ruleError}</Alert>{/if}
</div>

<RegexSearch id={searchId} bind:value={search} />
<TableViewControls {view} class={s.accessRules.length === 0 ? '' : 'lg:hidden'} />
	<ResponsiveTable class="mb-4">
		{#snippet cards()}
			{#if view.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
			{#each view.rows as rule (rule.id)}
				<CompactResourceCard>
					<div class="flex items-center gap-2"><strong class="min-w-0 flex-1 font-mono break-all">{rule.access_to}</strong><StatusChip status={rule.state || 'unknown'} /></div>
					<p class="text-xs text-ink-2">{t('wizard.access.permission')}: {rule.access_level}</p>
					{#if s.createdFs!.share_proto !== 'NFS'}<p class="text-xs text-ink-2">{t('wizard.access.accessKey')}: <span class="font-mono">{rule.access_key ? `${rule.access_key.slice(0, 12)}…` : t('wizard.access.pending')}</span></p>{/if}
					{#snippet actions()}{#if s.createdFs!.share_proto !== 'NFS' && rule.access_key}<Button size="sm" variant="secondary" onclick={() => s.copyKey(rule.access_key!, rule.id)}>{s.copiedKey === rule.id ? t('wizard.actions.copied') : t('wizard.actions.copy')}</Button>{/if}{/snippet}
				</CompactResourceCard>
			{/each}
		{/snippet}
	<div class="border border-line-2 rounded-lg overflow-hidden mb-4">
		<table class="w-full text-xs">
			<thead>
				<tr class="border-b border-line-2 text-ink-2 uppercase tracking-wide bg-surface-sunken/50">
					<TableColumnHeader {view} columnKey="target" />
					<TableColumnHeader {view} columnKey="level" />
					<TableColumnHeader {view} columnKey="status" />
					{#if s.createdFs!.share_proto !== 'NFS'}<th class="text-left px-3 py-2">{t('wizard.access.accessKey')}</th>{/if}
				</tr>
			</thead>
			<tbody>
				{#if view.rows.length === 0}
					<TablePlaceholderRow colspan={s.createdFs!.share_proto === 'NFS' ? 3 : 4}>{@render tableState()}</TablePlaceholderRow>
				{/if}
				{#each view.rows as rule (rule.id)}
					<tr class="border-b border-line last:border-0" in:rowEnter out:rowExit use:rowChanged={rule}>
						<td class="px-3 py-2 font-mono text-ink-2">{rule.access_to}</td>
						<td class="px-3 py-2">
							<span class="px-1.5 py-0.5 rounded {rule.access_level === 'rw' ? 'bg-surface-selected/30 text-warm-text' : 'bg-surface-sunken text-ink-2'}">{rule.access_level}</span>
						</td>
						<td class="px-3 py-2 text-ink-2">{rule.state}</td>
						{#if s.createdFs!.share_proto !== 'NFS'}
							<td class="px-3 py-2">
								{#if rule.access_key}
									<div class="flex items-center gap-1.5">
										<code class="text-ink-2 font-mono truncate max-w-[120px]">{rule.access_key.slice(0, 12)}…</code>
										<button onclick={() => s.copyKey(rule.access_key!, rule.id)}
											class="text-ink-2 hover:text-ink-2 transition-colors">
											{s.copiedKey === rule.id ? '✓' : '⎘'}
										</button>
									</div>
								{:else}
									<span class="text-ink-2">{t('wizard.access.pending')}</span>
								{/if}
							</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	</ResponsiveTable>

<div class="flex justify-end gap-3 mt-2">
	<button data-tour="file-storage-create-done" onclick={s.closeWizard} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors">{t('wizard.actions.skip')}</button>
	<button data-tour="file-storage-create-done" onclick={s.closeWizard} class="px-5 py-2 bg-green-700 hover:bg-green-600 text-ink-0 text-sm font-medium rounded-lg transition-colors">{t('wizard.actions.finish')}</button>
</div>
