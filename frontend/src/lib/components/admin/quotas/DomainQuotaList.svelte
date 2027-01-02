<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { auth } from '$lib/stores/auth';
	import { isSeparatedKind } from '$lib/stores/separatedSpace';
	import { t as tn } from '$lib/i18n/ns/nav';
	import { domainQuotaSummary, SUMMARY_FIELDS, type DomainQuotaRow, type SummaryField } from '$lib/api/domainQuotaSummary';
	import { quotaAmount, quotaFailure, quotaFieldLabel } from '$lib/components/iam/quotaMessages';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';

	let { pollMs = 2000 }: { pollMs?: number } = $props();
	// Bounded: a service that never answers must not keep the page asking.
	const MAX_POLLS = 15;
	const summaries = domainQuotaSummary(() => get(auth).token ?? undefined, () => get(auth).projectId ?? undefined);
	let rows = $state.raw<DomainQuotaRow[]>([]);
	let loading = $state(true);
	let error = $state('');
	let complete = $state(true);
	let limitsAvailable = $state(true);
	let waiting = $state(0);
	let gaveUp = $state(false);
	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function load(refresh = false) {
		const current = ++generation;
		clearTimeout(timer);
		loading = true; error = ''; gaveUp = false;
		try {
			const result = await summaries.summary([], refresh);
			if (current !== generation) return;
			rows = result.items; complete = result.complete; limitsAvailable = result.limits_available;
			schedule(current, 0);
		} catch (cause) {
			if (current === generation) { rows = []; error = quotaFailure(cause); }
		} finally {
			if (current === generation) loading = false;
		}
	}
	function schedule(current: number, polls: number) {
		const pending = rows.filter(row => row.state === 'pending').map(row => row.id).slice(0, 200);
		waiting = pending.length;
		if (!pending.length) return;
		if (polls >= MAX_POLLS) { gaveUp = true; return; }
		timer = setTimeout(async () => {
			try {
				const result = await summaries.summary(pending);
				if (current !== generation) return;
				const fresh = new Map(result.items.map(row => [row.id, row]));
				rows = rows.map(row => fresh.get(row.id) ?? row);
				schedule(current, polls + 1);
			} catch (cause) {
				if (current === generation) { gaveUp = true; error = quotaFailure(cause); }
			}
		}, pollMs);
	}
	onMount(() => { void load(); });
	onDestroy(() => { generation++; clearTimeout(timer); });

	const limitText = (row: DomainQuotaRow, field: SummaryField) =>
		!row.managed ? '—' : row.limits === null ? t('quotaPage.unknown') : row.limits[field] == null ? t('quotaPage.noLimit') : quotaAmount(row.limits[field]);
	const totalText = (row: DomainQuotaRow, value: number | null | undefined) =>
		row.state === 'pending' ? t('quotaPage.loadingTotals') : value == null ? t('quotaPage.unknown') : quotaAmount(value);
	const count = (row: DomainQuotaRow) => row.project_count === null ? t('quotaPage.unknown') : row.project_count.toLocaleString(intlLocale());
	const href = (row: DomainQuotaRow) => `/admin/quotas?domain=${encodeURIComponent(row.id)}`;
	const openable = (row: DomainQuotaRow) => !isSeparatedKind(row.kind);
	function notes(row: DomainQuotaRow): string[] {
		const result: string[] = [];
		if (row.kind === 'account') result.push(t('quotaPage.identityOnly'));
		else if (isSeparatedKind(row.kind)) result.push(tn('spaceUnavailable.title'));
		else if (!row.managed) result.push(t('quotaPage.noDomainLimit'));
		if (row.state === 'unavailable') result.push(t('quotaPage.totalsUnavailable'));
		if (row.unread_projects) result.push(t('quotaPage.unreadProjects', { count: row.unread_projects.toLocaleString(intlLocale()) }));
		if (row.unsettled) result.push(t('quotaPage.unsettled'));
		return result;
	}

	let search = $state('');
	const view = createTableView<DomainQuotaRow>({
		rows: () => rows, locale: () => intlLocale(), search: () => search, searchable: row => [row.name, row.id],
		columns: () => [
			{ key: 'name', label: t('quotaPage.domain'), value: row => row.name, filterable: false },
			{ key: 'projects', label: t('quotaPage.projects'), value: row => row.project_count, filterable: false },
			...SUMMARY_FIELDS.map(field => ({ key: field, label: quotaFieldLabel(field), value: (row: DomainQuotaRow) => row.allocated?.[field] ?? null, filterable: false }))
		]
	});
</script>

{#snippet cell(row: DomainQuotaRow, field: SummaryField)}
	<dl class="space-y-0.5 text-xs tabular-nums">
		<div><dt class="inline text-ink-2">{t('quotaPage.domainLimit')}</dt> <dd class="inline text-ink-0">{limitText(row, field)}</dd></div>
		{#if row.managed}
			<div><dt class="inline text-ink-2">{t('quotaPage.allocated')}</dt> <dd class="inline">{totalText(row, row.allocated?.[field])}</dd></div>
			<div><dt class="inline text-ink-2">{t('quotaPage.inUse')}</dt> <dd class="inline">{totalText(row, row.in_use?.[field])}</dd></div>
		{/if}
	</dl>
{/snippet}
{#snippet nameCell(row: DomainQuotaRow)}
	{#if openable(row)}<a class="inline-flex min-h-11 items-center break-all font-medium text-ink-0 underline" href={href(row)}>{row.name || row.id}</a>
	{:else}<span class="break-all font-medium">{row.name || row.id}</span>{/if}
	{#each notes(row) as note}<p class="text-xs text-ink-2">{note}</p>{/each}
{/snippet}

<div class="space-y-3">
	<div class="flex flex-wrap items-start gap-2">
		<p class="mr-auto max-w-3xl text-sm text-ink-2">{t('quotaPage.listHelp')}</p>
		<Button variant="secondary" size="sm" disabled={loading} onclick={() => load(true)}>{t('quotaPage.refresh')}</Button>
	</div>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	{#if !loading && !error && !complete}<Alert tone="warning">{t('quotaPage.incomplete')}</Alert>{/if}
	{#if !limitsAvailable}<Alert tone="warning">{t('quotaPage.limitsUnavailable')}</Alert>{/if}
	{#if gaveUp && waiting}<Alert tone="warning">{t('quotaPage.pendingGaveUp')}</Alert>{/if}
	{#if loading && !rows.length}
		<LoadingState variant="surface" />
	{:else if rows.length}
		<TableControls {view} id="domain-quota-search" bind:search />
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as row (row.id)}
					<CompactResourceCard>
						{@render nameCell(row)}
						<p class="text-xs text-ink-2">{t('quotaPage.projects')}: {count(row)}</p>
						<div class="grid grid-cols-2 gap-2">
							{#each SUMMARY_FIELDS as field}<div><h3 class="text-xs font-semibold text-ink-0">{quotaFieldLabel(field)}</h3>{@render cell(row, field)}</div>{/each}
						</div>
					</CompactResourceCard>
				{/each}
			{/snippet}
			<TableShell><table>
				<thead><tr>
					<TableColumnHeader {view} columnKey="name" /><TableColumnHeader {view} columnKey="projects" />
					{#each SUMMARY_FIELDS as field}<TableColumnHeader {view} columnKey={field} />{/each}
				</tr></thead>
				<tbody>
					{#each view.rows as row (row.id)}
						<tr data-testid={`domain-quota-${row.id}`}>
							<td>{@render nameCell(row)}</td>
							<td class="tabular-nums">{count(row)}</td>
							{#each SUMMARY_FIELDS as field}<td>{@render cell(row, field)}</td>{/each}
						</tr>
					{/each}
				</tbody>
			</table></TableShell>
		</ResponsiveTable>
	{/if}
</div>
