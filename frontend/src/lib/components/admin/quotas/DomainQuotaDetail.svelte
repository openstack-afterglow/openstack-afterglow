<script lang="ts">
	import { onDestroy, onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { auth } from '$lib/stores/auth';
	import { isSeparatedKind } from '$lib/stores/separatedSpace';
	import SpaceFeatureNotice from '../../SpaceFeatureNotice.svelte';
	import { domainQuotaSummary, PROJECT_PAGE, SUMMARY_FIELDS, type DomainProjectQuotaPage, type DomainProjectQuotaRow, type SummaryField } from '$lib/api/domainQuotaSummary';
	import { createAdminQuotasController } from '$lib/stores/adminQuotasController.svelte';
	import { quotaAmount, quotaFailure, quotaFieldLabel } from '$lib/components/iam/quotaMessages';
	import DomainBudgetEditor from '$lib/components/admin/domains/DomainBudgetEditor.svelte';
	import ProjectSelector from '$lib/components/admin/quotas/ProjectSelector.svelte';
	import ProjectQuotaEditorPanel from '$lib/components/admin/quotas/ProjectQuotaEditorPanel.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pagination from '$lib/components/ui/Pagination.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';

	/** One domain: its limit and its projects, or with `project` that project's quota editor. */
	let { domainId, project = '' }: { domainId: string; project?: string } = $props();
	const summaries = domainQuotaSummary(() => get(auth).token ?? undefined, () => get(auth).projectId ?? undefined);
	const ctrl = createAdminQuotasController({
		token: () => get(auth).token ?? undefined,
		projectId: () => get(auth).projectId ?? undefined,
		userId: () => get(auth).userId ?? undefined,
	});
	const domain = $derived(ctrl.domains.find(row => row.id === domainId));
	const domainName = $derived(domain?.name || domainId);
	let page = $state.raw<DomainProjectQuotaPage | null>(null);
	let kind = $state<string | null>(null);
	let offset = $state(0);
	let loading = $state(true);
	let error = $state('');
	let generation = 0;

	async function load(refresh = false) {
		const current = ++generation;
		loading = true; error = '';
		try {
			const result = await summaries.projects(domainId, offset, refresh);
			if (current !== generation) return;
			if (result.domain_id !== domainId) throw new Error(t('quotaPage.unavailable'));
			page = result;
		} catch (cause) {
			if (current === generation) { page = null; error = quotaFailure(cause); }
		} finally {
			if (current === generation) loading = false;
		}
	}
	/** Whether this domain has a limit at all; the server decides which kinds are managed. */
	async function loadKind() {
		try {
			kind = (await summaries.summary([domainId])).items.find(row => row.id === domainId)?.kind ?? '';
		} catch {
			kind = '';
		}
	}
	const separated = $derived(isSeparatedKind(kind ?? undefined));
	const managed = $derived(!!kind && !separated);
	function turn(next: number) { offset = next; void load(); }
	onMount(() => { ctrl.selectedDomainId = domainId; void ctrl.loadDomains(); void loadKind(); });
	$effect(() => { if (managed) untrack(() => void ctrl.loadProjects()); });
	// The list is read again when an edit is left, so it shows the new limits.
	$effect(() => { if (managed && !project) untrack(() => void load()); });
	onDestroy(() => { generation++; });

	const listHref = $derived(`/admin/quotas?domain=${encodeURIComponent(domainId)}`);
	const editHref = (id: string) => `${listHref}&project=${encodeURIComponent(id)}`;
	const selected = $derived(ctrl.projects.find(row => row.id === project));
	const projectName = $derived(selected?.name ?? page?.items.find(row => row.id === project)?.name ?? project);
	// Only refuse when a loaded directory says so; an empty or failed one is left to the server.
	const foreign = $derived(!!project && !selected && !ctrl.loading && !ctrl.refreshing && !ctrl.projectsError && ctrl.projects.length > 0);
	const value = (row: DomainProjectQuotaRow, field: SummaryField, key: 'limit' | 'in_use') => row.quotas[field]?.[key] ?? null;
	const amount = (row: DomainProjectQuotaRow, field: SummaryField, key: 'limit' | 'in_use') =>
		value(row, field, key) === null ? t('quotaPage.unknown') : quotaAmount(value(row, field, key));

	let search = $state('');
	const view = createTableView<DomainProjectQuotaRow>({
		rows: () => page?.items ?? [], locale: () => intlLocale(), search: () => search, searchable: row => [row.name, row.id],
		columns: () => [
			{ key: 'name', label: t('quotaPage.name'), value: row => row.name, filterable: false },
			...SUMMARY_FIELDS.map(field => ({ key: field, label: quotaFieldLabel(field), value: (row: DomainProjectQuotaRow) => value(row, field, 'limit'), filterable: false }))
		]
	});
</script>

{#snippet cell(row: DomainProjectQuotaRow, field: SummaryField)}
	<dl class="space-y-0.5 text-xs tabular-nums">
		<div><dt class="inline text-ink-2">{t('quotaPage.projectLimit')}</dt> <dd class="inline text-ink-0">{amount(row, field, 'limit')}</dd></div>
		<div><dt class="inline text-ink-2">{t('quotaPage.inUse')}</dt> <dd class="inline">{amount(row, field, 'in_use')}</dd></div>
	</dl>
{/snippet}
{#snippet edit(row: DomainProjectQuotaRow)}
	<Button variant="secondary" size="sm" href={editHref(row.id)} ariaLabel={t('quotaPage.editQuotaFor', { name: row.name || row.id })}>{t('quotaPage.editQuota')}</Button>
{/snippet}

<div class="space-y-4">
	<div class="flex flex-wrap items-center gap-2">
		<Button variant="ghost" size="sm" href="/admin/quotas">{t('quotaPage.backToDomains')}</Button>
		{#if project && managed}<Button variant="ghost" size="sm" href={listHref}>{t('quotaPage.backToProjects', { name: domainName })}</Button>{/if}
	</div>
	<h2 class="break-all text-lg font-semibold text-ink-0">{project ? `${domainName} / ${projectName}` : domainName}</h2>

	{#if separated}
		<SpaceFeatureNotice />
	{:else if kind === null}
		<LoadingState variant="section" />
	{:else if !managed}
		<Alert tone="warning">{t('quotaPage.unavailable')}</Alert>
	{:else if project}
		{#if foreign}<Alert tone="warning">{t('quotaPage.projectDomainMismatch')}</Alert>
		{:else if ctrl.loading}<LoadingState variant="section" />
		{:else}{#key project}<ProjectQuotaEditorPanel projectId={project} />{/key}{/if}
	{:else}
		<section><DomainBudgetEditor {domainId} embedded /></section>
		<p class="text-sm"><a class="inline-flex min-h-11 items-center underline" href={`/admin/domains/${encodeURIComponent(domainId)}?tab=compute`}>{t('quotaPage.computePools')}</a></p>

		<section class="space-y-3 border-t border-line pt-4" aria-labelledby="domain-project-quotas">
			<div class="flex flex-wrap items-center gap-2">
				<h3 id="domain-project-quotas" class="mr-auto text-base font-semibold text-ink-0">{t('quotaPage.projectsTitle')}</h3>
				<Button variant="secondary" size="sm" disabled={loading} onclick={() => load(true)}>{t('quotaPage.refresh')}</Button>
			</div>
			{#if page && page.total > PROJECT_PAGE}
				<div class="max-w-md">
					<ProjectSelector projects={ctrl.projects} loading={ctrl.loading || ctrl.refreshing} disabled={!!ctrl.projectsError} onSelected={(id) => { if (id) void goto(editHref(id)); }} />
				</div>
				<p class="text-xs text-ink-2">{t('quotaPage.pageSearchHelp')}</p>
			{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if page && !page.complete}<Alert tone="warning">{t('quotaPage.incomplete')}</Alert>{/if}
			{#if loading && !page}
				<LoadingState variant="section" />
			{:else if page && !page.total}
				<p class="text-sm text-ink-2">{t('quotaPage.noProjects')}</p>
			{:else if page}
				<TableControls {view} id="domain-project-quota-search" bind:search />
				<ResponsiveTable>
					{#snippet cards()}
						{#each view.rows as row (row.id)}
							<CompactResourceCard>
								<div class="flex flex-wrap items-center gap-2"><h4 class="min-w-0 break-all text-sm font-medium">{row.name || row.id}</h4>{#if !row.enabled}<Pill tone="neutral">{t('quotaPage.disabled')}</Pill>{/if}</div>
								<div class="grid grid-cols-2 gap-2">
									{#each SUMMARY_FIELDS as field}<div><h5 class="text-xs font-semibold text-ink-0">{quotaFieldLabel(field)}</h5>{@render cell(row, field)}</div>{/each}
								</div>
								{#snippet actions()}{@render edit(row)}{/snippet}
							</CompactResourceCard>
						{/each}
					{/snippet}
					<TableShell><table>
						<thead><tr>
							<TableColumnHeader {view} columnKey="name" />
							{#each SUMMARY_FIELDS as field}<TableColumnHeader {view} columnKey={field} />{/each}
							<th>{t('quotaPage.actions')}</th>
						</tr></thead>
						<tbody>
							{#each view.rows as row (row.id)}
								<tr>
									<td><span class="break-all font-medium">{row.name || row.id}</span>{#if !row.enabled} <Pill tone="neutral">{t('quotaPage.disabled')}</Pill>{/if}</td>
									{#each SUMMARY_FIELDS as field}<td>{@render cell(row, field)}</td>{/each}
									<td>{@render edit(row)}</td>
								</tr>
							{/each}
						</tbody>
					</table></TableShell>
				</ResponsiveTable>
				{#if page.total > PROJECT_PAGE}
					<Pagination page={Math.floor(offset / PROJECT_PAGE) + 1} totalPages={Math.ceil(page.total / PROJECT_PAGE)} hasPrev={offset > 0 && !loading} hasNext={offset + PROJECT_PAGE < page.total && !loading} onPrev={() => turn(Math.max(0, offset - PROJECT_PAGE))} onNext={() => turn(offset + PROJECT_PAGE)} />
				{/if}
			{/if}
		</section>
	{/if}
</div>
