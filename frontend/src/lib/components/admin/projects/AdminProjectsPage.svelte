<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { createTableView, type TableViewState } from '$lib/utils/tableView.svelte';
	import { domainColumn, domainLabeler, filteredDomain, linkDomainFilter, showDomain } from '$lib/utils/domainFilter.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { onDestroy, onMount } from 'svelte';
	import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
	import { derived, get } from 'svelte/store';
	import { api, ApiError } from '$lib/api/client';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import ResourceToolbar from '$lib/components/ui/ResourceToolbar.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import AdminProjectTable from '$lib/components/admin/projects/AdminProjectTable.svelte';
	import Pagination from '$lib/components/ui/Pagination.svelte';
	import AdminProjectCreateModal from '$lib/components/admin/projects/AdminProjectCreateModal.svelte';
	import AdminProjectEditModal from '$lib/components/admin/projects/AdminProjectEditModal.svelte';
	import AdminProjectDeleteModal from '$lib/components/admin/projects/AdminProjectDeleteModal.svelte';
	import AdminProjectAccessModal from '$lib/components/admin/projects/AdminProjectAccessModal.svelte';

	import type { DirectoryDomain, DirectoryProject as Project, ProjectDirectory } from '$lib/types/adminDirectory';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	// The answer holds every project of every domain, so search, filters, order and counts are never partial.
	let projects = $state.raw<Project[]>([]);
	let domains = $state.raw<DirectoryDomain[]>([]);
	let listComplete = $state(true);
	let domainsComplete = $state(true);
	const domainName = $derived(domainLabeler(domains));
	const tableState = $state<TableViewState>({ sort: { key: 'created', direction: 'desc' }, filters: {} });
	linkDomainFilter(tableState);
	let loading = $state(true);
	let refreshing = $state(false);
	let pageSize = $state(20);
	let currentPage = $state(1);
	let search = $state('');

	let error = $state('');

	let showCreate = $state(false);
	let editProject = $state<Project | null>(null);
	let deleteProject = $state<Project | null>(null);
	let accessProject = $state<Project | null>(null);
	// Only the project this page just created carries the tutorial delete anchor.
	let createdProject = $state<{ id: string | null; name: string; domain_id: string } | null>(null);
	const createdProjectId = $derived.by(() => {
		const created = createdProject;
		if (!created) return null;
		return projects.find((p) => (created.id ? p.id === created.id : p.name === created.name && p.domain_id === created.domain_id))?.id ?? null;
	});

	let copiedId = $state<string | null>(null);
	let loadGeneration = 0;
	let disposed = false;

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	let ownerRevision = 0;
	let observedOwner: string | undefined;
	const unsubscribeOwner = derived([auth, authReady, projectSwitching, logoutInProgress], ([state, ready, switching, loggingOut]) => JSON.stringify([
		state.sessionId, state.userId, state.identityDomainId, state.domainId, state.projectId,
		state.isSystemAdmin, state.isDomainManager,
		!!state.token, ready, switching, loggingOut
	])).subscribe(owner => {
		if (owner === observedOwner) return;
		const changed = observedOwner !== undefined;
		observedOwner = owner; ownerRevision++;
		if (!changed) return;
		loadGeneration++;
		projects = []; domains = [];
		search = ''; tableView.reset();
		loading = false; refreshing = false; error = '';
		editProject = null; deleteProject = null; accessProject = null; showCreate = false; createdProject = null;
	});
	function clearFilters() {
		search = '';
		tableState.filters = {};
	}

	function copyId(id: string) {
		navigator.clipboard.writeText(id).then(() => {
			copiedId = id;
			setTimeout(() => { copiedId = null; }, 1500);
		});
	}

	async function load(fresh = false) {
		if (disposed || !get(authReady) || get(projectSwitching) || get(logoutInProgress)) return;
		const generation = ++loadGeneration;
		const requestOwner = ownerRevision;
		const requestProjectId = projectId;
		const owns = () => !disposed && generation === loadGeneration && ownerRevision === requestOwner && projectId === requestProjectId;
		if (projects.length === 0) loading = true;
		else refreshing = true;
		error = '';
		try {
			const res = await api.get<ProjectDirectory>('/api/v1/admin/projects/directory', token, requestProjectId, { refresh: fresh });
			if (!owns()) return;
			projects = res.items;
			domains = res.domains;
			listComplete = res.complete;
			domainsComplete = res.domains_complete;
		} catch (e) {
			if (owns()) {
				projects = [];
				error = e instanceof ApiError ? e.message : t('projectPage.loadFailed');
			}
		} finally {
			if (owns()) {
				loading = false;
				refreshing = false;
			}
		}
	}

	const ar = createAutoRefresh(() => load(), {
		storageKey: 'admin-projects',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 60,
		intervalOptions: [30, 60],
	});

	onMount(() => {
		if (window.matchMedia('(max-width: 767px)').matches) pageSize = 10;
		load();
	});

	onDestroy(() => { disposed = true; loadGeneration += 1; unsubscribeOwner(); });
	const tableView = createTableView<Project>({ rows: () => projects, state: tableState, locale: () => intlLocale(), search: () => search, searchable: row => [row.name, row.description, row.id, row.domain_id, domainName(row.domain_id)], columns: () => [
		{ key: 'name', label: t('form.name'), value: row => row.name, filterable: false },
		{ key: 'description', label: t('form.description'), value: row => row.description || null, filterable: false },
		domainColumn<Project>(t('directory.domain'), domains),
		{ key: 'status', label: t('projectTable.status'), value: row => row.enabled, format: (_, row) => t(row.enabled ? 'state.enabled' : 'state.disabled') },
		{ key: 'id', label: t('projectDetail.projectId'), value: row => row.id, filterable: false },
		{ key: 'created', label: t('projectTable.createdAt'), value: row => (row.created_at ? Date.parse(row.created_at) : null), filterable: false }
	] });
	const hasFilters = $derived(Boolean(search || Object.keys(tableView.filters).length));
	const totalPages = $derived(Math.max(1, Math.ceil(tableView.rows.length / pageSize)));
	const pagedProjects = $derived(tableView.rows.slice((currentPage - 1) * pageSize, currentPage * pageSize));
	$effect(() => {
		void search; void pageSize; void JSON.stringify([tableView.filters, tableView.sort]);
		currentPage = 1;
	});
	$effect(() => { if (currentPage > totalPages) currentPage = totalPages; });
</script>

<PageShell>
	<PageHeader breadcrumb={t('projectPage.breadcrumb')} title={t('projectPage.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="admin-projects" compactOnMobile />
			<button
				data-tour="admin-projects-create-open"
				onclick={() => { showCreate = true; }}
				class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg"
			>{t('projectPage.create')}</button>
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={loading || refreshing}
				onManualRefresh={() => load(true)}
			/>
			<div class="flex items-center gap-1 text-xs text-ink-2 max-md:hidden">
				{t('projectPage.show')}
				{#each [10, 20, 30] as n}
					<button
						onclick={() => { pageSize = n; }}
						aria-pressed={pageSize === n}
						class="px-2 py-0.5 rounded {pageSize === n ? 'bg-surface-selected text-ink-0 shadow-[inset_0_0_0_1px_var(--color-line-2)]' : 'bg-surface-sunken hover:bg-surface-selected text-ink-2'}"
					>{n.toLocaleString(intlLocale())}</button>
				{/each}
			</div>
		{/snippet}
	</PageHeader>

	<ResourceToolbar label={t('projectPage.filters')} class="mb-3">
		<TableControls view={tableView} id="admin-project-search" bind:search class="lg:hidden" />
		<Button variant="ghost" size="sm" disabled={!hasFilters} onclick={clearFilters}>{t('projectPage.reset')}</Button>
	</ResourceToolbar>
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2 mb-3" data-tour="admin-projects-results">
		{#if !loading}<span aria-live="polite">{error ? t('projectPage.resultsUnavailable') : t('directory.projectResults', { count: tableView.rows.length.toLocaleString(intlLocale()), total: projects.length.toLocaleString(intlLocale()) })}</span>{/if}
	</div>
	{#if error}<Alert class="mb-3">{error}</Alert>{/if}
	{#if !loading && !error}
		{#if !listComplete}<Alert tone="warning" class="mb-3">{t('directory.incomplete')}</Alert>{/if}
		{#if !domainsComplete}<Alert tone="warning" class="mb-3">{t('directory.domainsIncomplete')}</Alert>{/if}
	{/if}

	{#if loading}
		<LoadingState variant="surface" label={t('projectPage.loading')} />
	{:else}
		<div class="bg-surface-base border border-line rounded-lg p-5">
			{#if !error && !pagedProjects.length}<p class="py-6 text-center text-sm text-ink-2">{projects.length ? tc('table.noMatches') : t('projectPage.empty')}</p>{/if}
			<AdminProjectTable
				projects={pagedProjects}
				view={tableView}
				{domainName}
				{copiedId}
				onCopyId={copyId}
				onEdit={(p) => (editProject = p)}
				onAccess={(p) => (accessProject = p)}
				onDelete={(p) => (deleteProject = p)}
				tourDeleteId={createdProjectId}
			/>

		</div>
		<Pagination
			page={currentPage}
			{totalPages}
			hasPrev={currentPage > 1}
			hasNext={currentPage < totalPages}
			onPrev={() => { currentPage -= 1; }}
			onNext={() => { currentPage += 1; }}
		/>
	{/if}
</PageShell>

<AdminProjectCreateModal {domains} initialDomainId={filteredDomain(tableState)} bind:open={showCreate} onCreated={(project) => { createdProject = project; showDomain(tableState, project.domain_id); load(true); }} />
<AdminProjectEditModal domainId={editProject?.domain_id ?? ''} project={editProject} onClose={() => (editProject = null)} onSuccess={() => load(true)} />
<AdminProjectDeleteModal domainId={deleteProject?.domain_id ?? ''} project={deleteProject} onClose={() => (deleteProject = null)} onSuccess={() => load(true)} />
<AdminProjectAccessModal domainId={accessProject?.domain_id ?? ''} project={accessProject} onClose={() => (accessProject = null)} />
