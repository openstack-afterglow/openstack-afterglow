<script lang="ts">
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t as tr } from '$lib/i18n/ns/database';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { createAdminDatabaseInstanceDetailController } from '$lib/stores/adminDatabaseInstanceDetailController.svelte';
	import Button from '$lib/components/ui/Button.svelte';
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
		void $authDisplayContext.key;
		if (instanceId) {
			untrack(() => { void ctrl.loadTab(tab); });
		}
	});
</script>

<PageShell>
	<div class="flex min-w-0 flex-wrap items-center gap-2 mb-2">
		<a href="/admin/database-instances" class="text-ink-2 hover:text-ink-2 text-sm">{tr('instances.title')}</a>
		<span class="text-ink-2">/</span>
		<span class="text-ink-0 text-sm font-medium break-all">{ctrl.instance?.name ?? page.params.id?.slice(0, 8)}</span>
	</div>

	{#if ctrl.instance}<DbInstanceHeader instance={ctrl.instance} />{/if}
	{#if ctrl.instance && ctrl.loadError}<p role="alert" class="text-state-danger-text text-sm">{ctrl.loadError}</p>{/if}

		<DbDetailTabs {active} onselect={(tab) => void goto(detailTabUrl(page.url, tab), { reset: false })}>
			{#snippet children(tab)}
				{#if !ctrl.instance}
					<div class="rounded-xl border border-line bg-surface-base p-4">
						{#if ctrl.loading}<LoadingState variant="surface" />
						{:else if ctrl.loadError}<p role="alert" class="text-state-danger-text text-sm">{ctrl.loadError}</p>
						{:else}<p class="text-ink-2 text-sm">{tr('instance.notFound')}</p>{/if}
					</div>
				{:else if tab === 'overview'}
					<DbInstanceMetaGrid instance={ctrl.instance} />
					{#if ctrl.canMutate}
						<Button variant="danger-outline" size="sm" onclick={ctrl.deleteInstance} disabled={ctrl.deleting}>
							{#if ctrl.deleting}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{tr('state.deleting')}</span></span>{:else}{tr('actions.deleteInstance')}{/if}
						</Button>
					{/if}
				{:else if tab === 'connection'}
					<DbConnectionInfoCard instance={ctrl.instance} rootInfo={ctrl.rootInfo} enablingRoot={ctrl.enablingRoot} canMutate={ctrl.canMutate} onEnableRoot={ctrl.enableRoot} />
				{:else if tab === 'databases'}
					<DbDatabasesSection
						databases={ctrl.databases}
						loading={ctrl.isTabLoading('databases')}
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
						loading={ctrl.isTabLoading('users')}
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
						loading={ctrl.isTabLoading('backups')}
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
</PageShell>
