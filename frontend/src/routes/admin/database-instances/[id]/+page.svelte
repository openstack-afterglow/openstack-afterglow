<script lang="ts">
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t as tr } from '$lib/i18n/ns/database';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { createAdminDatabaseInstanceDetailController } from '$lib/stores/adminDatabaseInstanceDetailController.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import DbInstanceHeader from '$lib/components/admin/database-instances/id/DbInstanceHeader.svelte';
	import DbConnectionInfoCard from '$lib/components/admin/database-instances/id/DbConnectionInfoCard.svelte';
	import DbDatabasesSection from '$lib/components/admin/database-instances/id/DbDatabasesSection.svelte';
	import DbUsersSection from '$lib/components/admin/database-instances/id/DbUsersSection.svelte';
	import DbBackupsSection from '$lib/components/admin/database-instances/id/DbBackupsSection.svelte';
	import DbInstanceMetaGrid from '$lib/components/admin/database-instances/id/DbInstanceMetaGrid.svelte';

	import { detailTab, detailTabUrl } from '$lib/components/database/detailTabs';
	import DbDetailTabs from '$lib/components/database/DbDetailTabs.svelte';
	import { goto } from '$app/navigation';
	const instanceId = $derived(page.params.id);
	const active = $derived(detailTab(page.url));

	const ctrl = createAdminDatabaseInstanceDetailController({
		instanceId: () => instanceId!,
		token: () => $auth.token ?? undefined,
		projectId: () => $auth.projectId ?? undefined,
		owner: () => $authDisplayContext.key,
	});

	ctrl.watchStatus();
	$effect(() => {
		void $authDisplayContext.key;
		if (instanceId) untrack(() => { void ctrl.loadInstance(); });
	});
	$effect(() => {
		const tab = active;
		if (instanceId && ctrl.instance?.id === instanceId) {
			untrack(() => { void ctrl.loadTab(tab); });
		}
	});
</script>

<PageShell>
	<div class="flex items-center gap-2 mb-2">
		<a href="/admin/database-instances" class="text-ink-2 hover:text-ink-2 text-sm">{tr('instances.title')}</a>
		<span class="text-ink-2">/</span>
		<span class="text-ink-0 text-sm font-medium">{ctrl.instance?.name ?? page.params.id?.slice(0, 8)}</span>
	</div>

	{#if ctrl.loading}
		<LoadingState variant="surface" />
	{:else if ctrl.loadError}
		<div role="alert" class="text-state-danger-text text-sm">{ctrl.loadError}</div>
	{:else if !ctrl.instance}
		<div class="text-ink-2 text-sm">{tr('instance.notFound')}</div>
	{:else}
		<DbInstanceHeader instance={ctrl.instance} />

		<DbDetailTabs {active} onselect={(tab) => void goto(detailTabUrl(page.url, tab), { keepFocus: true, noScroll: true })}>
			{#snippet children(tab)}
				{#if !ctrl.instance || ctrl.tabLoading}
					<LoadingState variant="surface" />
				{:else if tab === 'overview'}
					<DbInstanceMetaGrid instance={ctrl.instance} />
					{#if ctrl.canMutate}
						<button onclick={ctrl.deleteInstance} disabled={ctrl.deleting}
							class="text-red-400 hover:text-red-300 disabled:text-ink-3 text-sm px-3 py-1.5 rounded border border-red-900 hover:border-red-700 transition-colors">
							{#if ctrl.deleting}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.deleting')}</span></span>{:else}{tr('actions.deleteInstance')}{/if}
						</button>
					{/if}
				{:else if tab === 'connection'}
					<DbConnectionInfoCard instance={ctrl.instance} rootInfo={ctrl.rootInfo} enablingRoot={ctrl.enablingRoot} canMutate={ctrl.canMutate} onEnableRoot={ctrl.enableRoot} />
				{:else if tab === 'databases'}
					<DbDatabasesSection
						databases={ctrl.databases}
						canMutate={ctrl.canMutate}
						loadError={ctrl.databasesReadError}
						deletingDb={ctrl.deletingDb}
						addError={ctrl.dbError}
						creating={ctrl.creatingDb}
						onAdd={ctrl.createDb}
						onDelete={ctrl.deleteDb}
					/>
				{:else if tab === 'users'}
					<DbUsersSection
						users={ctrl.users}
						canMutate={ctrl.canMutate}
						loadError={ctrl.usersReadError}
						deletingUser={ctrl.deletingUser}
						addError={ctrl.userError}
						creating={ctrl.creatingUser}
						onAdd={ctrl.createUser}
						onDelete={ctrl.deleteUser}
					/>
				{:else}
					<DbBackupsSection
						backups={ctrl.backups}
						canMutate={ctrl.canMutate}
						loadError={ctrl.backupsReadError}
						deletingBackup={ctrl.deletingBackup}
						restoringBackup={ctrl.restoringBackup}
						addError={ctrl.backupError}
						creating={ctrl.creatingBackup}
						onAdd={ctrl.createBackup}
						onDelete={ctrl.deleteBackup}
						onRestore={ctrl.restoreBackup}
					/>
				{/if}
			{/snippet}
		</DbDetailTabs>
	{/if}
</PageShell>
