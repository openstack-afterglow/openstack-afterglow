<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import TableState from '$lib/components/ui/TableState.svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { createAdminGroupsController } from '$lib/stores/adminGroupsController.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import ResourceToolbar from '$lib/components/ui/ResourceToolbar.svelte';
	import { untrack } from 'svelte';
	import { createTableView, type TableViewState } from '$lib/utils/tableView.svelte';
	import { domainColumn, domainLabeler, filteredDomain, linkDomainFilter, showDomain } from '$lib/utils/domainFilter.svelte';
	import type { Group } from '$lib/types/adminGroup';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { createPrivateViewScope } from '$lib/utils/privateViewScope';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import GroupMembers, { createGroupMembersViewState, type GroupMembersViewState } from '$lib/components/admin/groups/GroupMembers.svelte';
	import AdminGroupsTable from '$lib/components/admin/groups/AdminGroupsTable.svelte';
	import Pagination from '$lib/components/ui/Pagination.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import GroupCreateModal from '$lib/components/admin/groups/GroupCreateModal.svelte';
	import GroupEditModal from '$lib/components/admin/groups/GroupEditModal.svelte';
	import GroupDeleteConfirmModal from '$lib/components/admin/groups/GroupDeleteConfirmModal.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { isTourActive } from '$lib/tutorial/engine';

	const privateScope = createPrivateViewScope();
	const owner = $derived(JSON.stringify([sessionScopeKey($auth), $privateScope, $authReady, $projectSwitching, !!$auth.token]));

	const ctrl = createAdminGroupsController({
		token: () => $authReady && !$projectSwitching && $auth.isSystemAdmin ? $auth.token ?? undefined : undefined,
		projectId: () => $auth.projectId ?? undefined,
		actorId: () => $auth.userId ?? undefined,
		owner: () => owner,
	});

	const domainName = $derived(domainLabeler(ctrl.domains));
	const tableState = $state<TableViewState>({ sort: null, filters: {} });
	linkDomainFilter(tableState);

	const memberViews = new Map<string, GroupMembersViewState>();
	function memberView(id: string): GroupMembersViewState {
		const existing = memberViews.get(id);
		if (existing) return existing;
		const state = $state(createGroupMembersViewState());
		memberViews.set(id, state);
		return state;
	}
	function toggleMembers(group: Group) {
		// Opening a group again starts without the conditions of the last time.
		memberViews.delete(group.id);
		void ctrl.toggleMembers(group);
	}
	const groupView = createTableView<Group>({
		rows: () => ctrl.groups,
		state: tableState,
		locale: intlLocale,
		columns: () => [
			{ key: 'name', label: t('form.name'), value: (group) => group.name, searchText: (group) => [group.id] },
			domainColumn<Group>(t('directory.domain'), ctrl.domains),
			{ key: 'description', label: t('form.description'), value: (group) => group.description || null },
			{ key: 'id', label: 'ID', value: (group) => group.id },
			{ key: 'created', label: t('projectTable.createdAt'), value: (group) => group.created_at ? Date.parse(group.created_at) : null, format: (_value, group) => group.created_at ? new Date(group.created_at).toLocaleDateString(intlLocale(), { timeZone: 'UTC' }) : t('groupCard.unknownDate') },
		],
	});
	const hasFilters = $derived(Object.keys(groupView.filters).length > 0);
	// While a guided tour runs, the group it just created is pinned first so its delete anchor stays in view.
	const filteredGroups = $derived.by(() => {
		const rows = groupView.rows;
		const created = ctrl.createdGroupId;
		const index = created && isTourActive() ? rows.findIndex((group) => group.id === created) : -1;
		return index > 0 ? [rows[index], ...rows.slice(0, index), ...rows.slice(index + 1)] : rows;
	});
	const PAGE_SIZE = 20;
	let page = $state(1);
	const totalPages = $derived(Math.max(1, Math.ceil(filteredGroups.length / PAGE_SIZE)));
	const pagedGroups = $derived(filteredGroups.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE));
	$effect(() => { void JSON.stringify([groupView.filters, groupView.sort]); page = 1; });
	$effect(() => { if (page > totalPages) page = totalPages; });
	let viewOwner = untrack(() => owner);
	$effect(() => {
		if (owner === viewOwner) return;
		viewOwner = owner;
		untrack(() => { groupView.reset(); memberViews.clear(); });
	});
	async function createGroup(name: string, description: string, domainId: string) {
		const created = await ctrl.createGroup(name, description, domainId);
		if (created) showDomain(tableState, domainId);
		return created;
	}

	const ar = createAutoRefresh(() => ctrl.load(), {
		storageKey: 'admin-groups',
		invokeOnMount: false,
		defaultActive: true,
		defaultInterval: 60,
		intervalOptions: [30, 60]
	});

</script>

{#snippet groupTableState()}
	<TableState loading={ctrl.loading} error={ctrl.error} total={ctrl.groups.length} empty={t('groupPage.empty')} label={t('groupPage.loading')} />
{/snippet}

<PageShell>
	<PageHeader breadcrumb={t('groupPage.breadcrumb')} title={t('groupPage.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="admin-groups" compactOnMobile />
			<button data-tour="admin-groups-create-open" onclick={() => { ctrl.showCreate = true; ctrl.createError = ''; }} class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg">{t('groupPage.create')}</button>
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={ctrl.loading || ctrl.refreshing}
				onManualRefresh={() => ctrl.load(true)}
			/>
		{/snippet}
	</PageHeader>

	<ResourceToolbar label={t('groupPage.filters')} class="mb-3">
		<TableControls view={groupView} class="lg:hidden" />
		<Button variant="ghost" size="sm" disabled={!hasFilters && !groupView.sort} onclick={() => { groupView.reset(); }}>{t('groupPage.reset')}</Button>
	</ResourceToolbar>

	<!-- Settled once the tour's group is deleted and the list reload finished. -->
	<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2 mb-3" data-tour="admin-groups-results" data-tour-settled={!ctrl.createdGroupId && !ctrl.deleting && !ctrl.loading && !ctrl.refreshing ? 'true' : 'false'}>
		{#if !ctrl.loading}<span aria-live="polite">{ctrl.error ? t('groupPage.resultsUnavailable') : t('groupPage.results', { shown: filteredGroups.length.toLocaleString(intlLocale()), total: ctrl.groups.length.toLocaleString(intlLocale()) })}</span>{/if}
	</div>

	{#if !ctrl.loading && !ctrl.error}
		{#if !ctrl.complete}<Alert tone="warning" class="mb-3">{t('directory.incomplete')}</Alert>{/if}
		{#if !ctrl.domainsComplete}<Alert tone="warning" class="mb-3">{t('directory.domainsIncomplete')}</Alert>{/if}
	{/if}

	<AdminGroupsTable
		groups={pagedGroups}
		view={groupView}
		{domainName}
		openId={ctrl.expandedGroup}
		placeholder={groupTableState}
		tourDeleteId={ctrl.createdGroupId}
		onToggleMembers={toggleMembers}
		onEdit={(group) => { ctrl.editGroup = group; ctrl.editError = ''; }}
		onDelete={(group) => { ctrl.deleteGroup = group; ctrl.deleteError = ''; }}
	>
		{#snippet members(group)}
			<GroupMembers
				{group}
				viewState={memberView(group.id)}
				members={ctrl.groupMembers[group.id] ?? []}
				membersLoading={ctrl.membersLoading[group.id] ?? false}
				membersError={ctrl.membersError[group.id] ?? ''}
				usersError={ctrl.usersError}
				usersLoading={ctrl.usersLoading}
				allUsers={ctrl.allUsers}
				userDomainId={ctrl.userDomainId}
				sourceGeneration={ctrl.sourceGeneration}
				sourceDomains={ctrl.sourceDomains}
				sourceDomainsLoading={ctrl.sourceDomainsLoading}
				sourceDomainsError={ctrl.sourceDomainsError}
				onSelectUserDomain={ctrl.selectUserDomain}
				onRetrySourceDomains={() => ctrl.loadSourceDomains(true)}
				addError={ctrl.addMemberError[group.id] ?? ''}
				addSaving={ctrl.addMemberSaving[group.id] ?? false}
				onAddMember={(userId) => ctrl.addMember(group.id, userId)}
				onRemoveMember={(userId) => ctrl.removeMember(group.id, userId)}
				onRetryUsers={ctrl.loadUsers}
			/>
		{/snippet}
	</AdminGroupsTable>
	<Pagination {page} {totalPages} hasPrev={page > 1} hasNext={page < totalPages} onPrev={() => { page -= 1; }} onNext={() => { page += 1; }} />
</PageShell>

<GroupCreateModal bind:open={ctrl.showCreate} creating={ctrl.creating} error={ctrl.createError} domains={ctrl.domains} initialDomainId={filteredDomain(tableState)} onCreate={createGroup} />
<GroupEditModal bind:target={ctrl.editGroup} updating={ctrl.updating} error={ctrl.editError} domainName={ctrl.editGroup ? domainName(ctrl.editGroup.domain_id) : ''} onSave={ctrl.updateGroup} />
<GroupDeleteConfirmModal bind:target={ctrl.deleteGroup} deleting={ctrl.deleting} error={ctrl.deleteError} onConfirm={ctrl.confirmDelete} />
