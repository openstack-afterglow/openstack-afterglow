<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { isSystemAccount } from '$lib/utils/systemAccount';
	import { createTableView, type TableViewState } from '$lib/utils/tableView.svelte';
	import { domainColumn, domainLabeler, filteredDomain, linkDomainFilter, showDomain } from '$lib/utils/domainFilter.svelte';
	import { ROLE_SCOPES, ROLE_SCOPE_LABELS, creationDateColumn, creationPathColumn, creationPathLabel, roleColumn } from '$lib/utils/userDirectory';
	import { t as tc } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { onDestroy, onMount, untrack } from 'svelte';
	import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
	import { derived } from 'svelte/store';
	import { api, ApiError } from '$lib/api/client';
	import type { User } from '$lib/types/common';
	import type { DirectoryDomain, DirectoryUser, RoleScope, UserDirectory } from '$lib/types/adminDirectory';
	import type { DomainAccountResult } from '$lib/types/auth';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import AdminUsersTable from '$lib/components/admin/users/AdminUsersTable.svelte';
	import AdminUserCreateModal, { type NewUser } from '$lib/components/admin/users/AdminUserCreateModal.svelte';
	import AdminUserEditModal from '$lib/components/admin/users/AdminUserEditModal.svelte';
	import AdminUserDeleteModal from '$lib/components/admin/users/AdminUserDeleteModal.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { isTourActive } from '$lib/tutorial/engine';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as tt } from '$lib/i18n/ns/tutorial';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { domainPath } from '$lib/api/domains';
	import { t as td } from '$lib/i18n/ns/domain-admin';
	let alive = true;
	let loadGeneration = 0;
	let activityGeneration = 0;
	let creationRevision = $state(0);
	let creationOwner = '';
	let creationToken: string | undefined;
	let creationProject: string | undefined;
	let creationAllowed = $state(false);
	const unsubscribeCreation = derived([auth, authReady, projectSwitching, logoutInProgress], ([state, ready, switching, loggingOut]) => ({ state, ready, switching, loggingOut })).subscribe(({ state, ready, switching, loggingOut }) => {
		const owner = JSON.stringify([state.sessionId, state.userId, state.identityDomainId, state.domainId, state.projectId, state.isSystemAdmin, ready, switching, loggingOut]);
		if (owner !== creationOwner) { creationOwner = owner; creationRevision++; }
		creationToken = state.token ?? undefined;
		creationProject = state.projectId ?? undefined;
		creationAllowed = !!state.token && !!state.userId && state.isSystemAdmin === true && ready && !switching && !loggingOut;
	});
	let loadError = $state('');
	let activityError = $state('');
	onDestroy(() => { alive = false; loadGeneration += 1; activityGeneration += 1; creationRevision++; unsubscribeCreation(); });

	// The answer holds every user of every domain, so search, filters, order and counts are never partial.
	let allUsers = $state.raw<DirectoryUser[]>([]);
	let domains = $state.raw<DirectoryDomain[]>([]);
	let rolesUnchecked = $state.raw<RoleScope[]>([]);
	let creationUnchecked = $state(false);
	let listComplete = $state(true);
	let domainsComplete = $state(true);
	const domainName = $derived(domainLabeler(domains));
	const tableState = $state<TableViewState>({ sort: { key: 'created', direction: 'desc' }, filters: {} });
	linkDomainFilter(tableState);
	const selectedDomain = $derived(filteredDomain(tableState));
	let loading = $state(true);
	let refreshing = $state(false);
	let showCreate = $state(false);
	let editUser = $state<User | null>(null);
	let deleteSelection = $state<{ user: DirectoryUser; revision: number; domain: string } | null>(null);
	let preparingDelete = $state(false);
	let deleting = $state(false);
	let deletePreparation = 0;
	// Only the user this page just created during a running tour carries the tutorial delete anchor.
	let tourCreatedId = $state<string | null>(null);
	// 검색·정렬·필터 (auto-refresh 갱신 시에도 유지됨)
	let search = $state('');

	// 클라이언트 페이지네이션
	let currentPage = $state(1);
	const PAGE_SIZE = 20;

	// 활동 로그 카드
	interface ActivityEvent {
		id: number;
		created_at: string;
		username: string;
		action: string;
		resource_name: string | null;
		status: string;
	}
	let activityLog = $state<ActivityEvent[]>([]);
	let loadingActivity = $state(false);

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	// 집계 통계: 필터와 무관한 전체 도메인 합계
	const stats = $derived({
		total: allUsers.length,
		enabled: allUsers.filter((u) => u.enabled).length,
		disabled: allUsers.filter((u) => !u.enabled).length
	});

	// 검색 + 필터 + 정렬
	const tableView = createTableView<DirectoryUser>({ rows: () => allUsers, state: tableState, locale: () => intlLocale(), search: () => search, searchable: row => [row.name, row.email, row.id, row.domain_id, domainName(row.domain_id), creationPathLabel(row), ...ROLE_SCOPES.flatMap(scope => row.roles[scope].map(role => role.name))].map(value => String(value ?? '')), columns: () => [
		// Names, addresses and IDs are unique per row: search finds them, a checkbox per user would not.
		{ key: 'name', label: t('userTable.name'), value: row => row.name, filterable: false },
		{ key: 'email', label: t('userTable.email'), value: row => row.email || null, filterable: false },
		domainColumn<DirectoryUser>(t('directory.domain'), domains),
		{ key: 'status', label: t('userTable.status'), value: row => row.enabled, format: (_, row) => t(row.enabled ? 'userTable.enabled' : 'userTable.disabled') },
		...ROLE_SCOPES.map(scope => roleColumn(scope, rolesUnchecked)),
		creationPathColumn(),
		creationDateColumn(),
		{ key: 'id', label: t('userTable.id'), value: row => row.id, filterable: false }
	] });
	// While a tour runs, keep the user it just created on page 1 so the delete step can anchor on it.
	const filteredUsers = $derived.by(() => {
		const rows = tableView.rows;
		const created = tourCreatedId ? rows.find((row) => row.id === tourCreatedId) : undefined;
		return created && isTourActive() ? [created, ...rows.filter((row) => row !== created)] : rows;
	});
	let activitySearch = $state('');
	const activityView = createTableView<ActivityEvent>({ rows: () => activityLog, locale: () => intlLocale(), search: () => activitySearch, columns: () => [
		{ key: 'created', label: tc('table.issued'), value: row => row.created_at },
		{ key: 'user', label: t('userTable.name'), value: row => row.username },
		{ key: 'action', label: t('projectTable.actions'), value: row => row.action },
		{ key: 'resource', label: t('form.name'), value: row => row.resource_name },
		{ key: 'status', label: t('userTable.status'), value: row => row.status }
	] });

	const totalPages = $derived(Math.max(1, Math.ceil(filteredUsers.length / PAGE_SIZE)));
	const pagedUsers = $derived(
		filteredUsers.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)
	);

	// 필터·정렬 변경 시 첫 페이지로 리셋
	$effect(() => {
		// eslint-disable-next-line @typescript-eslint/no-unused-expressions
		search;
		JSON.stringify(tableView.filters);
		tableView.sort;
		currentPage = 1;
	});
	$effect(() => { if (currentPage > totalPages) currentPage = totalPages; });

	async function loadAll(fresh = false): Promise<boolean> {
		if (!alive) return false;
		const generation = ++loadGeneration;
		const boundary = creationRevision;
		const requestToken = token;
		const requestProject = projectId;
		const owns = () => alive && generation === loadGeneration && requestToken === token && requestProject === projectId && boundary === creationRevision;
		loadError = '';
		if (allUsers.length === 0) loading = true;
		else refreshing = true;
		try {
			const res = await api.get<UserDirectory>('/api/v1/admin/users/directory', requestToken, requestProject, { refresh: fresh });
			if (!owns()) return false;
			allUsers = res.items;
			domains = res.domains;
			rolesUnchecked = res.roles_unchecked;
			creationUnchecked = res.creation_unchecked;
			listComplete = res.complete;
			domainsComplete = res.domains_complete;
			return true;
		} catch (e) {
			if (owns()) { allUsers = []; loadError = e instanceof ApiError ? e.message : td('users.loadFailed'); }
			return false;
		} finally {
			if (owns()) { loading = false; refreshing = false; }
		}
	}

	let shownActivityScope = '';
	async function loadActivity(fresh = false) {
		if (!alive) return;
		const generation = ++activityGeneration;
		const boundary = creationRevision;
		const requestToken = token;
		const requestProject = projectId;
		const requestDomain = selectedDomain;
		const owns = () => alive && generation === activityGeneration && requestToken === token && requestProject === projectId && requestDomain === selectedDomain && boundary === creationRevision;
		activityError = '';
		const activityScope = `${requestDomain}:${requestProject}:${boundary}`;
		// Only a refresh of the same scope keeps its rows; another domain/project starts from the loader.
		if (activityScope !== shownActivityScope) activityLog = [];
		shownActivityScope = activityScope;
		loadingActivity = true;
		try {
			const path = '/api/v1/admin/users/activity?limit=10';
			const data = await api.get<ActivityEvent[]>(requestDomain ? domainPath(path, requestDomain) : path, requestToken, requestProject, { refresh: fresh });
			if (owns()) activityLog = Array.isArray(data) ? data : [];
		} catch (e) {
			if (owns()) { activityLog = []; activityError = e instanceof ApiError ? e.message : td('users.activityFailed'); }
		} finally {
			if (owns()) loadingActivity = false;
		}
	}

	async function create(form: NewUser): Promise<string | DomainAccountResult> {
		if (!alive || !creationAllowed) return td('scope.invalid');
		const boundary = creationRevision;
		const owns = () => alive && creationAllowed && boundary === creationRevision;
		try {
			const result = await api.post<DomainAccountResult>(
				'/api/v1/admin/users',
				{ domain_id: form.domain_id, name: form.name, email: form.email, password: form.password, enabled: form.enabled },
				creationToken,
				creationProject,
				{ replayOnUnauthorized: false }
			);
			if (!owns()) return td('scope.invalid');
			if (isTourActive()) tourCreatedId = result.user_id;
			showDomain(tableState, form.domain_id);
			await loadAll(true);
			return owns() ? result : td('scope.invalid');
		} catch (e) {
			if (!owns()) return td('scope.invalid');
			return e instanceof ApiError ? e.message : t('userPage.createFailed');
		}
	}

	async function update(
		id: string,
		form: { name: string; email: string; password: string; enabled: boolean }
	): Promise<string | true> {
		const target = allUsers.find(user => user.id === id);
		// The request names the row's own domain; the server compares it with Keystone again.
		if (!alive || !target || isSystemAccount(target) || editUser?.id !== id || editUser.domain_id !== target.domain_id) return td('scope.invalid');
		try {
			await api.patch(
				domainPath(`/api/v1/admin/users/${encodeURIComponent(id)}`, target.domain_id),
				{
					name: form.name,
					email: form.email || null,
					enabled: form.enabled,
					...(form.password ? { password: form.password } : {})
				},
				token,
				projectId
			);
			await loadAll(true);
			return true;
		} catch (e) {
			return e instanceof ApiError ? e.message : t('userPage.updateFailed');
		}
	}
	async function openDelete(user: DirectoryUser) {
		if (!alive || !creationAllowed || deleting || preparingDelete || isSystemAccount(user) || user.id === $auth.userId) return;
		const boundary = creationRevision;
		const targetDomain = user.domain_id;
		const request = ++deletePreparation;
		preparingDelete = true;
		// Every new confirmation rereads native inventory, including after an uncertain write.
		const loaded = await loadAll(true);
		if (!alive || request !== deletePreparation) return;
		preparingDelete = false;
		if (!loaded || !creationAllowed || boundary !== creationRevision) return;
		const target = allUsers.find(item => item.id === user.id && item.domain_id === targetDomain);
		if (target && !isSystemAccount(target)) deleteSelection = { user: { ...target }, revision: boundary, domain: targetDomain };
	}

	async function deleteUser(id: string, confirmation: string): Promise<true | { error: string; rereadRequired: boolean }> {
		const selected = deleteSelection;
		const owns = () => alive && creationAllowed && selected !== null && deleteSelection === selected && selected.revision === creationRevision;
		if (!owns() || !selected || deleting || isSystemAccount(selected.user) || confirmation !== id || selected.user.id !== id || selected.user.domain_id !== selected.domain || id === $auth.userId || !allUsers.some(user => user.id === id && user.domain_id === selected.domain && !isSystemAccount(user))) {
			return { error: td('scope.invalid'), rereadRequired: true };
		}
		deleting = true;
		try {
			await api.delete<void>(domainPath(`/api/v1/admin/users/${encodeURIComponent(id)}`, selected.domain), creationToken, creationProject, { replayOnUnauthorized: false });
			if (!owns()) return { error: td('scope.invalid'), rereadRequired: true };
			if (tourCreatedId === id) tourCreatedId = null;
			if (editUser?.id === id && editUser.domain_id === selected.domain) editUser = null;
			await Promise.all([loadAll(true), loadActivity(true)]);
			return owns() ? true : { error: td('scope.invalid'), rereadRequired: true };
		} catch (e) {
			if (!owns()) return { error: td('scope.invalid'), rereadRequired: true };
			return { error: e instanceof ApiError ? e.message : t('userDelete.failed'), rereadRequired: !(e instanceof ApiError) || e.status <= 0 || e.status >= 500 || e.status === 408 || e.status === 401 };
		} finally {
			deleting = false;
		}
	}

	function formatActivityTime(iso: string): string {
		if (!iso) return '—';
		return new Date(iso).toLocaleString(intlLocale(), {
			month: 'short',
			day: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	const ar = createAutoRefresh(
		async () => { await Promise.allSettled([loadAll(), loadActivity()]); },
		{
			storageKey: 'admin-users',
			invokeOnMount: false,
			defaultActive: true,
			defaultInterval: 60,
			intervalOptions: [30, 60]
		}
	);

	onMount(() => { void loadAll(); });
	// The change log follows the table's domain filter; without one it covers every domain.
	$effect(() => {
		void selectedDomain;
		untrack(() => { void loadActivity(); });
	});
</script>

{#if creationAllowed}{#key creationRevision}<AdminUserCreateModal bind:open={showCreate} {domains} initialDomainId={selectedDomain} onCreate={create} />{/key}{/if}
<AdminUserEditModal bind:user={editUser} domainId={editUser?.domain_id ?? ''} onUpdate={update} onAccessChanged={() => { void loadAll(true); }} />
{#each creationAllowed && deleteSelection && deleteSelection.revision === creationRevision ? [deleteSelection] : [] as target (target)}
	<AdminUserDeleteModal user={target.user} domainId={target.domain} domainName={domainName(target.domain)} onDelete={deleteUser} onClose={() => { if (deleteSelection === target) deleteSelection = null; }} />
{/each}

<PageShell>
	<div data-tour="admin-identity-header">
		<PageHeader breadcrumb={t('userPage.breadcrumb')} title={t('userPage.title')}>
		{#snippet actions()}
			<!-- The create/delete tour owns the invite bubble; the view tour starts on demand only. -->
			<TutorialStartButton tour="admin-users" label={tt('tours.adminUsers.startLabel')} compactOnMobile />
			<TutorialStartButton tour="admin-identity" compactOnMobile invite={false} />
			<button
				data-tour="admin-users-create-open"
				onclick={() => {
					showCreate = true;
				}}
				disabled={!creationAllowed}
				class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg"
				>{t('userPage.create')}</button
			>
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={loading || refreshing}
				onManualRefresh={() => {
					loadAll(true);
					loadActivity(true);
				}}
			/>
		{/snippet}
	</PageHeader>
	</div>
	{#if loadError}<Alert class="mb-4">{loadError}</Alert>{/if}
	{#if activityError}<Alert class="mb-4">{activityError}</Alert>{/if}
	{#if !loading && !loadError}
		{#if !listComplete}<Alert tone="warning" class="mb-4">{t('directory.incomplete')}</Alert>{/if}
		{#if !domainsComplete}<Alert tone="warning" class="mb-4">{t('directory.domainsIncomplete')}</Alert>{/if}
		{#if rolesUnchecked.length}<Alert tone="warning" class="mb-4">{t('userRoles.uncheckedNotice', { scopes: rolesUnchecked.map(scope => t(ROLE_SCOPE_LABELS[scope])).join(', ') })}</Alert>{/if}
		{#if creationUnchecked}<Alert tone="warning" class="mb-4">{t('userOrigin.uncheckedNotice')}</Alert>{/if}
	{/if}

	{#if loading}
		<LoadingState variant="surface" label={t('userPage.loading')} />
	{:else if !loadError}
		<!-- 통계 카드 + 최근 변경 로그 카드 -->
		<div class="grid grid-cols-1 md:grid-cols-3 gap-4 mb-5" data-tour="admin-identity-overview">
			<span class="sr-only" data-tour="admin-identity-overview-ready">{t('userPage.overviewReady')}</span>
			<!-- 집계 통계 -->
			<div class="md:col-span-2 bg-surface-base border border-line rounded-lg p-4" data-tour="admin-users-summary">
				<p class="text-xs font-semibold text-ink-2 mb-3">{t('userPage.overviewTitle')}</p>
				<div class="flex gap-8">
					<div class="text-center">
						<div class="text-2xl font-bold text-ink-0">{stats.total}</div>
						<div class="text-xs text-ink-2 mt-0.5">{t('userPage.total')}</div>
					</div>
					<div class="text-center">
						<div class="text-2xl font-bold text-[var(--color-state-success-text)]">{stats.enabled}</div>
						<div class="text-xs text-ink-2 mt-0.5">{t('userPage.enabled')}</div>
					</div>
					<div class="text-center">
						<div class="text-2xl font-bold text-[var(--color-state-danger-text)]">{stats.disabled}</div>
						<div class="text-xs text-ink-2 mt-0.5">{t('userPage.disabled')}</div>
					</div>
				</div>
			</div>

			<!-- 최근 변경 로그 -->
			<div class="bg-surface-base border border-line rounded-lg p-4">
				<p class="text-xs font-semibold text-ink-2 mb-2">{t('userPage.recentChanges')}</p>
				<TableControls view={activityView} id="admin-users-activity-search" bind:search={activitySearch} />
				<p class="text-xs text-ink-2">{tc('table.loadedScope')}</p>
				{#if loadingActivity && activityLog.length === 0}
					<p class="text-xs text-ink-2"><LoadingState variant="inline" label={t('userPage.loading')} /></p>
				{:else if activityLog.length === 0}
					<p class="text-xs text-ink-2">{t('userPage.noChanges')}</p>
				{:else}
					<ul class="space-y-1.5">
						{#each activityView.rows.slice(0, 5) as ev (ev.id)}
							<li class="text-xs text-ink-2 flex justify-between gap-2">
								<span class="truncate"
									><span class="text-ink-2">{ev.username}</span>
									{ev.action}</span
								>
								<span class="text-ink-2 shrink-0">{formatActivityTime(ev.created_at)}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		</div>
	{/if}

		<!-- 검색 · 정렬 · 필터 바 -->
		<div class="flex flex-wrap gap-2 mb-3" data-tour="admin-identity-filters">
			<TableControls view={tableView} id="admin-users-search" bind:search placeholder={t('userPage.searchPlaceholder')} class="lg:hidden" />
			{#if !loading && !loadError}<p class="w-full text-xs text-ink-2" aria-live="polite" data-testid="admin-users-results">{t('directory.userResults', { count: tableView.rows.length.toLocaleString(intlLocale()), total: allUsers.length.toLocaleString(intlLocale()) })}</p>{/if}
		</div>

		<div class="bg-surface-base border border-line rounded-lg p-5" data-tour="admin-identity-list">
				<div data-tour={!loading && !loadError ? 'admin-identity-list-ready' : undefined}>
				{#if !loading && !loadError && !pagedUsers.length}<p class="py-6 text-center text-sm text-ink-2">{tc('table.noMatches')}</p>{/if}
				<AdminUsersTable
					embedded
					users={pagedUsers}
					view={tableView}
					{domainName}
					{rolesUnchecked}
					{totalPages}
					{refreshing}
					page={currentPage}
					hasPrev={currentPage > 1}
					hasNext={currentPage < totalPages}
					actorId={$auth.userId}
					deleteDisabled={!creationAllowed || deleting || preparingDelete}
					tourDeleteId={tourCreatedId}
					onDelete={openDelete}
					onEdit={(u) => {
						if (!isSystemAccount(u)) editUser = u;
					}}
					onPrev={() => {
						currentPage = Math.max(1, currentPage - 1);
					}}
					onNext={() => {
						currentPage = Math.min(totalPages, currentPage + 1);
					}}
				/>
				</div>
		</div>
</PageShell>
