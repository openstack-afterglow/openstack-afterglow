<script lang="ts">
 import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
 import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
 import { untrack } from 'svelte';
 import { intlLocale } from '$lib/i18n/runtime.svelte';
 import { t as storageCommonT } from '$lib/i18n/ns/common';
 import { createTableView, type TableColumn, type TableViewState } from '$lib/utils/tableView.svelte';
 import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
 import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
 import RegexSearch from '$lib/components/ui/RegexSearch.svelte';

	import { t } from '$lib/i18n/ns/file-storage';
	import type { AccessRule } from '$lib/types/fileStorage';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { ResponsiveTable, CompactResourceCard, Button, StatusChip } from '$lib/components/ui';

	let {
		shareProto, accessRules, accessLoading, accessError,
		onAdd, onRevoke,
		addingRule, addError,
		revokingId,
		search = $bindable(''), tableState,
	}: {
		shareProto: string;
		accessRules: AccessRule[];
		accessLoading: boolean;
		accessError: string;
		onAdd: (form: { access_to: string; access_level: string }) => Promise<boolean>;
		onRevoke: (id: string) => Promise<void>;
		addingRule: boolean;
		addError: string;
		revokingId: string | null;
		search?: string;
		tableState: TableViewState;
	} = $props();

	let showAddRule = $state(false);
	let ruleForm = $state({ access_to: '', access_level: 'ro' });
	let copiedKey = $state<string | null>(null);

	async function handleAdd() {
		const success = await onAdd(ruleForm);
		if (success) {
			ruleForm = { access_to: '', access_level: 'ro' };
			showAddRule = false;
		}
	}

	async function copyKey(key: string, id: string) {
		await navigator.clipboard.writeText(key);
		copiedKey = id;
		setTimeout(() => (copiedKey = null), 2000);
	}
 const searchId = $props.id();
 const columns = $derived<TableColumn<AccessRule>[]>([
  { key: 'target', label: t('accessRules.target'), value: row => row.access_to },
  { key: 'level', label: t('accessRules.permission'), value: row => row.access_level },
  { key: 'status', label: t('accessRules.status'), value: row => row.state },
 ]);
 // Parent retains this object across error-gated remounts; scope resets mutate it in place.
 const view = createTableView({ state: untrack(() => tableState), locale: intlLocale,rows: () => accessRules, columns: () => columns, search: () => search, searchable: row => [row.id, row.access_to, row.access_level, row.state].map(value => String(value ?? ''))});
</script>

{#snippet accessPlaceholder()}
	{#if accessLoading && accessRules.length === 0}
		<div class="flex justify-center py-4"><LoadingState variant="surface" label={t('accessRules.loading')} /></div>
	{:else if accessError}
		<div role="alert" class="text-red-400 text-sm py-4">{accessError}</div>
	{:else if accessRules.length === 0}
		<p class="text-ink-2 text-sm text-center py-4">{t('accessRules.empty')}</p>
	{:else}
		<p role="status" class="py-4 text-sm text-ink-2">{storageCommonT('table.noMatches')}</p>
	{/if}
{/snippet}

<div class="bg-surface-base border border-line rounded-lg p-6 mb-4">
	<div class="flex items-center justify-between mb-4">
		<h2 class="text-sm font-semibold text-ink-2 uppercase tracking-wide">{t('accessRules.title', { type: shareProto === 'NFS' ? 'IP' : 'CephX' })}</h2>
		<button
			onclick={() => { showAddRule = !showAddRule; }}
			class="text-xs text-warm-text hover:text-warm-text-hover transition-colors"
		>
			{showAddRule ? t('accessRules.cancel') : t('accessRules.addToggle')}
		</button>
	</div>

	{#if showAddRule}
		<div class="bg-surface-sunken border border-line-2 rounded-lg p-4 mb-4">
			<div class="flex flex-wrap gap-3 items-end">
				<div class="min-w-0 flex-1 basis-40">
					<label class="block text-xs text-ink-2 mb-1">{shareProto === 'NFS' ? t('accessRules.ipCidr') : t('accessRules.cephId')}
					<input
						bind:value={ruleForm.access_to}
						type="text"
						placeholder={shareProto === 'NFS' ? t('accessRules.ipPlaceholder') : t('accessRules.cephPlaceholder')}
						class="w-full bg-surface-base border border-line-2 rounded px-3 py-1.5 text-ink-0 text-sm focus:outline-none focus:border-action-warm font-mono mt-1"
					/>
				</label>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1">{t('accessRules.permission')}
					<select
						bind:value={ruleForm.access_level}
						class="bg-surface-base border border-line-2 rounded px-3 py-1.5 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1"
					>
						<option value="ro">{t('accessRules.readOnly')}</option>
						<option value="rw">{t('accessRules.readWrite')}</option>
					</select>
					</label>
				</div>
				<button
					onclick={handleAdd}
					disabled={addingRule || !ruleForm.access_to.trim()}
					class="inline-flex items-center gap-1.5 px-4 py-1.5 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm text-sm rounded transition-colors"
				>
					{#if addingRule}<LoadingState variant="control" label="" />{/if}{addingRule ? t('accessRules.adding') : t('accessRules.add')}
				</button>
			</div>
			{#if addError}<p class="text-red-400 text-xs mt-2">{addError}</p>{/if}
		</div>
	{/if}

<RegexSearch id={searchId} bind:value={search} />
<TableViewControls {view} class={accessRules.length === 0 ? '' : 'lg:hidden'} />
	{#if accessLoading && accessRules.length > 0}<LoadingState variant="inline" label={t('accessRules.loading')} />{/if}
	{#if accessError && view.rows.length > 0}
		<div role="alert" class="text-red-400 text-sm py-4">{accessError}</div>
	{/if}
		<ResponsiveTable>
			{#snippet cards()}
				{#if view.rows.length === 0}<div class="col-span-full">{@render accessPlaceholder()}</div>{/if}
				{#each view.rows as rule (rule.id)}
					<CompactResourceCard>
						<div class="flex items-center gap-2"><strong class="min-w-0 flex-1 font-mono break-all">{rule.access_to ?? '-'}</strong><StatusChip status={rule.state || 'unknown'} class="text-xs" /></div>
						<p class="text-xs text-ink-2">{t('accessRules.permission')}: {rule.access_level}</p>
						{#snippet details()}<p class="font-mono break-all">ID: {rule.id}</p><p>{t('accessRules.accessKey')}: <span class="font-mono">{rule.access_key ? `${rule.access_key.slice(0, 16)}...` : '-'}</span></p>{/snippet}
						{#snippet actions()}
							{#if rule.access_key}<Button size="sm" variant="secondary" onclick={() => copyKey(rule.access_key!, rule.id)}>{copiedKey === rule.id ? t('accessRules.copied') : t('accessRules.copy')}</Button>{/if}
							<Button size="sm" variant="danger-outline" onclick={() => onRevoke(rule.id)} disabled={revokingId === rule.id}>{#if revokingId === rule.id}<LoadingState variant="control" label="" />{/if}{revokingId === rule.id ? t('accessRules.deleting') : t('accessRules.delete')}</Button>
						{/snippet}
					</CompactResourceCard>
				{/each}
			{/snippet}
		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
						<TableColumnHeader {view} columnKey="target" />
						<TableColumnHeader {view} columnKey="level" />
						<TableColumnHeader {view} columnKey="status" />
						<th class="text-left py-2 pr-4">{t('accessRules.accessKey')}</th>
						<th class="text-right py-2"></th>
					</tr>
				</thead>
				<tbody class="motion-stagger">
					{#if view.rows.length === 0}
						<TablePlaceholderRow colspan={5}>{@render accessPlaceholder()}</TablePlaceholderRow>
					{/if}
					{#each view.rows as rule (rule.id)}
						<tr class="border-b border-line/50" in:rowEnter out:rowExit use:rowChanged={rule}>
							<td class="py-2 pr-4 font-mono text-xs text-ink-2">{rule.access_to ?? '-'}</td>
							<td class="py-2 pr-4">
								<span class="text-xs px-1.5 py-0.5 rounded {rule.access_level === 'rw' ? 'bg-orange-900/30 text-orange-400' : 'bg-surface-sunken text-ink-2'}">
									{rule.access_level}
								</span>
							</td>
							<td class="py-2 pr-4 text-xs text-ink-2">{rule.state || '-'}</td>
							<td class="py-2 pr-4 text-xs font-mono">
								{#if rule.access_key}
									<div class="flex items-center gap-2">
										<span class="text-ink-2 truncate max-w-[120px]">{rule.access_key.slice(0, 16)}...</span>
										<button
											onclick={() => copyKey(rule.access_key!, rule.id)}
											class="text-xs px-1.5 py-0.5 rounded border transition-colors {copiedKey === rule.id ? 'border-green-700 text-green-400' : 'border-line-2 text-ink-2 hover:text-ink-1'}"
										>
											{copiedKey === rule.id ? t('accessRules.copied') : t('accessRules.copy')}
										</button>
									</div>
								{:else}
									<span class="text-ink-2">-</span>
								{/if}
							</td>
							<td class="py-2 text-right">
								<button
									onclick={() => onRevoke(rule.id)}
									disabled={revokingId === rule.id}
									class="inline-flex items-center gap-1 text-xs text-red-400 hover:text-red-300 disabled:opacity-40 transition-colors"
								>
									{#if revokingId === rule.id}<LoadingState variant="control" label="" />{/if}{revokingId === rule.id ? t('accessRules.deleting') : t('accessRules.delete')}
								</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		</ResponsiveTable>
</div>
