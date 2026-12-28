<script lang="ts">
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as tq } from '$lib/i18n/ns/workspace-iam';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { DomainQuotaRow } from '$lib/types/domainQuotaDirectory';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import { quotaAmount } from '$lib/components/iam/quotaMessages';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Pagination from '$lib/components/ui/Pagination.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import TableState from '$lib/components/ui/TableState.svelte';

	/** Every domain with its stored limits. Allocations and real use are read only for the domain that is opened. */
	let { domains, loading, error = '', partial = false, openId, onOpen, onRetry }: {
		domains: DomainQuotaRow[];
		loading: boolean;
		error?: string;
		partial?: boolean;
		openId: string;
		onOpen: (id: string) => void;
		onRetry: () => void;
	} = $props();

	const LIMITS = ['cores', 'ram', 'gigabytes', 'instances'] as const;
	const PAGE_SIZE = 20;
	function limitText(row: DomainQuotaRow, key: (typeof LIMITS)[number]): string {
		if (!row.managed) return '—';
		if (!row.ceilings) return tq('unknown');
		return row.ceilings[key] === undefined ? tq('notConfigured') : quotaAmount(row.ceilings[key]);
	}
	const poolText = (row: DomainQuotaRow) => row.pool ? t(`quotaPage.pool.${row.pool.state}`) : '—';
	const statusText = (row: DomainQuotaRow) => t(row.enabled ? 'state.enabled' : 'state.disabled');
	const columns = $derived<TableColumn<DomainQuotaRow>[]>([
		{ key: 'name', label: t('directory.domain'), value: (row) => row.name, searchText: (row) => [row.id] },
		{ key: 'status', label: t('projectTable.status'), value: (row) => row.enabled, format: (_, row) => statusText(row) },
		{ key: 'projects', label: t('quotaPage.projects'), value: (row) => row.projects },
		...LIMITS.map((key): TableColumn<DomainQuotaRow> => ({
			key, label: tq(`field.${key}`),
			// Unlimited sorts above every number; a missing limit sorts last.
			value: (row) => row.managed ? row.ceilings?.[key] === -1 ? Number.MAX_SAFE_INTEGER : row.ceilings?.[key] : null,
			filterValues: (row) => [limitText(row, key)],
			format: (value, row) => value == null ? limitText(row, key) : typeof value === 'number' ? limitText(row, key) : String(value),
		})),
		{ key: 'pool', label: t('quotaPage.pool.label'), value: (row) => row.pool?.state, format: (_, row) => poolText(row) },
	]);
	const view = createTableView<DomainQuotaRow>({ rows: () => domains, columns: () => columns, locale: intlLocale });
	let page = $state(1);
	const totalPages = $derived(Math.max(1, Math.ceil(view.rows.length / PAGE_SIZE)));
	const rows = $derived(view.rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE));
	$effect(() => { void JSON.stringify([view.filters, view.sort]); page = 1; });
	$effect(() => { if (page > totalPages) page = totalPages; });
</script>

{#snippet tableState()}
	<TableState {loading} {error} total={domains.length} empty={t('quotaPage.noDomains')}>
		{#snippet actions()}{#if error}<Button variant="secondary" size="sm" onclick={onRetry}>{t('quotaPage.retry')}</Button>{/if}{/snippet}
	</TableState>
{/snippet}
{#snippet openButton(row: DomainQuotaRow)}
	<Button variant={openId === row.id ? 'primary' : 'secondary'} size="sm" ariaPressed={openId === row.id} ariaLabel={t('quotaPage.openDomain', { name: row.name })} onclick={() => onOpen(openId === row.id ? '' : row.id)}>{t(openId === row.id ? 'quotaPage.close' : 'quotaPage.open')}</Button>
{/snippet}
{#snippet domainName(row: DomainQuotaRow)}
	<span class="break-words font-medium text-ink-0" title={row.id}>{row.name}</span>
	{#if row.unsettled}<Pill tone="warning">{t('quotaPage.unsettled')}</Pill>{/if}
{/snippet}

<TableControls {view} class="lg:hidden" />
{#if partial && !loading && !error}<Alert tone="warning" class="mb-3">{t('quotaPage.partial')}</Alert>{/if}
<ResponsiveTable>
	{#snippet cards()}
		{#if !rows.length}{@render tableState()}{/if}
		{#each rows as row (row.id)}
			<CompactResourceCard>
				<div class="flex flex-wrap items-center justify-between gap-2"><span>{@render domainName(row)}</span><Pill tone={row.enabled ? 'success' : 'neutral'}>{statusText(row)}</Pill></div>
				<dl class="grid grid-cols-2 gap-2 text-sm">{#each LIMITS as key (key)}<div><dt class="text-xs text-ink-2">{tq(`field.${key}`)}</dt><dd class="tabular-nums">{limitText(row, key)}</dd></div>{/each}</dl>
				{#snippet actions()}{@render openButton(row)}{/snippet}
				{#snippet details()}<p class="break-all font-mono text-xs text-ink-2">{row.id}</p><p class="mt-1 text-xs text-ink-2">{t('quotaPage.projects')}: {row.projects ?? tq('unknown')} · {t('quotaPage.pool.label')}: {poolText(row)}</p>{/snippet}
			</CompactResourceCard>
		{/each}
	{/snippet}
	<TableShell>
		<table aria-label={t('quotaPage.domainsTitle')}>
			<thead><tr>{#each columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}<th>{t('projectTable.actions')}</th></tr></thead>
			<tbody>
				{#if !rows.length}<TablePlaceholderRow colspan={columns.length + 1}>{@render tableState()}</TablePlaceholderRow>{/if}
				{#each rows as row (row.id)}
					<tr data-selected={openId === row.id}>
						<td class="max-w-72">{@render domainName(row)}</td>
						<td><Pill tone={row.enabled ? 'success' : 'neutral'}>{statusText(row)}</Pill></td>
						<td class="tabular-nums">{row.projects ?? tq('unknown')}</td>
						{#each LIMITS as key (key)}<td class="tabular-nums">{limitText(row, key)}</td>{/each}
						<td>{poolText(row)}</td>
						<td>{@render openButton(row)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</TableShell>
</ResponsiveTable>
<Pagination {page} {totalPages} hasPrev={page > 1} hasNext={page < totalPages} onPrev={() => { page -= 1; }} onNext={() => { page += 1; }} />
