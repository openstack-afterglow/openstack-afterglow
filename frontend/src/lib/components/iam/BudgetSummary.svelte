<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import RequestedQuotaTable from './RequestedQuotaTable.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { type DomainBudgets, type QuotaField, quotaBlocked } from '$lib/api/workspaceIam';
	import { t } from '$lib/i18n/ns/workspace-iam';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { quotaAmount as amount, quotaFieldLabel, quotaProblem, quotaSectionLabel } from './quotaMessages';
	let { data, busy = false, onRetry }: { data: DomainBudgets; busy?: boolean; onRetry?: (operationId: string) => void } = $props();
	function status(value: string) {
		const known = ['applying', 'unknown', 'partial', 'updated', 'reconciled', 'pending', 'writing', 'verified', 'observed', 'not_attempted', 'failed', 'superseded', 'project_deleted'] as const;
		return known.includes(value as typeof known[number]) ? t(`operation.${value as typeof known[number]}`) : `${t('unknown')} (${value})`;
	}
	function budgetState(key: string, within: boolean | null | undefined) {
		if (within == null) return t('unknown');
		if (within) return t('withinBudget');
		const over = data.over_allocated?.[key as QuotaField];
		return over == null ? data.allocations[key as QuotaField]?.limit === -1 ? t('overUnlimited') : t('overBudget') : t('overBy', { value: amount(over) });
	}
	const used = (key: string) => data.usage?.[key as QuotaField]?.in_use;
	const tableSearchId = $props.id();
	let tableSearch = $state('');
	const allocationRows = $derived(Object.entries(data.allocations));
	const tableView = createTableView<(typeof allocationRows)[number]>({ rows: () => allocationRows, locale: () => intlLocale(), search: () => tableSearch, columns: () => [
		{ key: 'metric', label: t('metric'), value: row => t(`field.${row[0] as QuotaField}`) },
		{ key: 'ceiling', label: t('ceiling'), value: row => data.ceilings[row[0] as QuotaField] },
		{ key: 'allocated', label: t('allocated'), value: row => row[1]?.limit },
		{ key: 'inUse', label: t('inUse'), value: row => used(row[0]) },
		{ key: 'default', label: t('default'), value: row => data.defaults[row[0] as QuotaField] },
		{ key: 'budgetState', label: t('budgetState'), value: row => budgetState(row[0], row[1]?.within_budget) }
	] });
	let operationsSearch = $state('');
	const operationsView = createTableView<DomainBudgets['operations'][number]>({ rows: () => data.operations, locale: () => intlLocale(), search: () => operationsSearch, columns: () => [
		{ key: 'id', label: t('operations'), value: row => row.id },
		{ key: 'project', label: t('project'), value: row => row.project_id },
		{ key: 'status', label: t('budgetState'), value: row => status(row.status) },
		{ key: 'created', label: t('observedAt'), value: row => row.created_at }
	] });
</script>

<div class="space-y-4">
	<Alert tone="info">{t('allocationHelp')}</Alert>
	{#if data.drift}<Alert tone="warning">{t('drift')}</Alert>{/if}
	{#if quotaBlocked(data)}<Alert tone="warning">{t('durableBlocker')}{#if data.blocking_operation_id}<code class="mt-1 block text-xs [overflow-wrap:anywhere]">{data.blocking_operation_id}</code>{/if}</Alert>{/if}
	<TableControls view={tableView} id={tableSearchId} bind:search={tableSearch} class="lg:hidden" />
	<ResponsiveTable>
		{#snippet cards()}
			{#each tableView.rows as [key, metric]}{#if metric}<CompactResourceCard>
				<h3 class="text-sm font-medium">{t(`field.${key as QuotaField}`)}</h3><p class="text-sm">{t('ceiling')}: {key in data.ceilings ? amount(data.ceilings[key as QuotaField]) : t('notConfigured')}</p><p class="text-sm">{t('allocated')}: {amount(metric.limit)} · {t('inUse')}: {amount(used(key))}</p><p class="text-xs">{budgetState(key, metric.within_budget)}</p>
				{#snippet details()}<dl class="space-y-1 text-xs"><div>{t('default')}: {key in data.defaults ? amount(data.defaults[key as QuotaField]) : t('notConfigured')}</div></dl><code class="text-xs">{key}</code>{#if metric.error}<code class="block text-xs">{metric.error}</code>{/if}{/snippet}
			</CompactResourceCard>{/if}{/each}
		{/snippet}
	<TableShell><table><thead><tr><TableColumnHeader view={tableView} columnKey="metric" /><TableColumnHeader view={tableView} columnKey="ceiling" /><TableColumnHeader view={tableView} columnKey="allocated" /><TableColumnHeader view={tableView} columnKey="inUse" /><TableColumnHeader view={tableView} columnKey="default" /><TableColumnHeader view={tableView} columnKey="budgetState" /></tr></thead><tbody>
		{#each tableView.rows as [key, metric]}
			{#if metric}<tr><td>{t(`field.${key as QuotaField}`)}<code class="block text-xs text-ink-2">{key}</code></td><td>{key in data.ceilings ? amount(data.ceilings[key as QuotaField]) : t('notConfigured')}</td><td>{amount(metric.limit)}{#if metric.error}<code class="block text-xs text-ink-2">{metric.error}</code>{/if}</td><td>{amount(used(key))}</td><td>{key in data.defaults ? amount(data.defaults[key as QuotaField]) : t('notConfigured')}</td><td>{budgetState(key, metric.within_budget)}</td></tr>{/if}
		{/each}
	</tbody></table></TableShell>
	</ResponsiveTable>
	{#if data.derived}{@const backup = data.derived.backup_gigabytes}<p class="text-sm text-ink-2" data-testid="domain-backup-capacity">{t('domainBackupCapacity', { ceiling: backup.ceiling == null ? t('notConfigured') : amount(backup.ceiling), allocated: amount(backup.limit), used: amount(backup.in_use) })}</p>{/if}
	<section class="space-y-2">
		<h3 class="text-sm font-semibold text-ink-0">{t('operations')}</h3>
		<TableControls view={operationsView} id={`${tableSearchId}-operations`} bind:search={operationsSearch} compact />
		{#if !data.operations.length}<p class="text-sm text-ink-2">{t('noOperations')}</p>{/if}
		{#each operationsView.rows as operation (operation.id)}
			<details class="rounded-lg border border-line p-3">
				<summary class="cursor-pointer text-sm text-ink-1 [overflow-wrap:anywhere]">{status(operation.status)} · {operation.project_id} · {operation.id}</summary>
				<p class="my-2 text-xs text-ink-2">{operation.created_at}</p>
				<RequestedQuotaTable requested={operation.requested} />

				<ul class="mt-2 space-y-1 text-sm text-ink-2">{#each Object.entries(operation.sections) as [section, state]}<li>{quotaSectionLabel(section)}: {status(state.status)}{#if state.error} · {quotaProblem(state.error) ?? state.error}{/if}{#if state.observed}<dl class="pl-4">{#each Object.entries(state.observed) as [key, value]}<div><dt class="inline">{quotaFieldLabel(key)}: </dt><dd class="inline">{amount(value)}</dd></div>{/each}</dl>{/if}</li>{/each}</ul>
				{#if onRetry && operation.retryable}
					<div class="mt-3 space-y-2"><p class="text-sm text-ink-2">{operation.retry_after_seconds ? t('retryWait', { seconds: operation.retry_after_seconds }) : t('retryHelp')}</p><Button variant="secondary" size="sm" disabled={busy || !!operation.retry_after_seconds} onclick={() => onRetry(operation.id)}>{t('retry')}</Button></div>
				{/if}
			</details>
		{/each}
	</section>
</div>
