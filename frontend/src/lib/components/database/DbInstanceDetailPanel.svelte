<script lang="ts">
	import { t as tr } from '$lib/i18n/ns/database';
	import { untrack } from 'svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { createDbInstanceDetailController, provideDbInstanceDetailController } from '$lib/stores/dbInstanceDetailController.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import DbInstanceHeader from '$lib/components/database/DbInstanceHeader.svelte';
	import DbInfoSection from '$lib/components/database/DbInfoSection.svelte';
	import DbConnectionSection from '$lib/components/database/DbConnectionSection.svelte';
	import DbDatabasesSection from '$lib/components/database/DbDatabasesSection.svelte';
	import DbUsersSection from '$lib/components/database/DbUsersSection.svelte';
	import DbBackupsSection from '$lib/components/database/DbBackupsSection.svelte';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';

	import DbDetailTabs from './DbDetailTabs.svelte';
	import type { DbDetailTab } from './detailTabs';

	interface Props {
		active?: DbDetailTab;
		onselect?: (tab: DbDetailTab) => void;
		instanceId: string;
		token?: string;
		projectId?: string;
		onClose?: () => void;
		onDeleted?: () => void;
	}

	let { instanceId, token, projectId, onClose, onDeleted, active = $bindable<DbDetailTab>('overview'), onselect = (tab) => { active = tab; } }: Props = $props();

	const s = createDbInstanceDetailController({
		instanceId: () => instanceId,
		active: () => active,
		token: () => token,
		projectId: () => projectId,
		owner: () => $authDisplayContext.key,
		onDeleted: () => onDeleted?.(),
	});
	provideDbInstanceDetailController(s);
	let previousOwner = '';
	let previousToken: string | undefined;

	$effect(() => {
		const owner = JSON.stringify([instanceId, projectId, $authDisplayContext.key]);
		const credential = token;
		const tab = active;
		if (instanceId) {
			untrack(() => {
				if (previousOwner !== owner || previousToken !== credential) {
					if (previousOwner !== owner) s.reset();
					previousOwner = owner;
					previousToken = credential;
					void s.refresh();
				} else {
					void s.loadTab(tab);
				}
			});
		}
	});
</script>

<div class="flex min-h-full flex-col {s.loading && !s.instance ? '' : 'p-4 md:p-6 space-y-4'}">
	<DbInstanceHeader {onClose} />

	{#if s.loading && !s.instance}
		<LoadingState variant="surface" label={tr('state.loading')} />
	{:else if s.instanceReadError}
		<Alert tone="danger">{s.instanceReadError}</Alert>
	{:else if !s.instance}
		<div class="text-ink-2 text-sm">{tr('instance.notFound')}</div>
	{:else}
		<DbDetailTabs {active} {onselect}>
			{#snippet children(tab)}
				{#if s.tabLoading}
					<LoadingState variant="surface" />
				{:else if s.tabError}
					<Alert tone="danger">{s.tabError}</Alert>
				{:else if tab === 'overview'}
					<DbInfoSection />
					<button onclick={() => s.deleteInstance()} disabled={s.deleting}
						class="mt-4 inline-flex items-center gap-1.5 text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-1.5 rounded border border-red-900 hover:border-red-700 transition-colors">
						{#if s.deleting}<LoadingState variant="control" label="" />{/if}{s.deleting ? tr('state.deleting') : tr('actions.deleteInstance')}
					</button>
				{:else if tab === 'connection'}
					<DbConnectionSection />
				{:else if tab === 'databases'}
					<DbDatabasesSection />
				{:else if tab === 'users'}
					<DbUsersSection />
				{:else}
					<DbBackupsSection />
				{/if}
			{/snippet}
		</DbDetailTabs>
	{/if}
</div>
