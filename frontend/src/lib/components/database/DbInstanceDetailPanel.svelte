<script lang="ts">
	import { t as tr } from '$lib/i18n/ns/database';
	import { t as tc } from '$lib/i18n/ns/common';
	import { untrack } from 'svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { createDbInstanceDetailController, provideDbInstanceDetailController } from '$lib/stores/dbInstanceDetailController.svelte';
	import Button from '$lib/components/ui/Button.svelte';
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

<div class="flex min-h-full flex-col space-y-4 p-4 md:p-6">
	<DbInstanceHeader {onClose} />

	{#if s.loading && !s.instance}
		<div class="rounded-lg border border-line bg-surface-base p-4"><LoadingState variant="section" label={tr('state.loading')} /></div>
	{:else if s.instanceReadError && !s.instance}
		<Alert tone="danger">{s.instanceReadError}</Alert>
	{:else if !s.instance}
		<div class="text-ink-2 text-sm">{tr('instance.notFound')}</div>
	{:else}
		{#if s.instanceReadError}<Alert tone="warning">{s.instanceReadError} · {tc('table.lastSuccessfulRead')}</Alert>{/if}
		<DbDetailTabs {active} {onselect}>
			{#snippet children(tab)}
				{#if tab === 'overview'}
					<DbInfoSection />
					<Button variant="danger-outline" size="sm" onclick={() => s.deleteInstance()} disabled={s.deleting} class="mt-4">
						{#if s.deleting}<LoadingState variant="control" label="" />{/if}{s.deleting ? tr('state.deleting') : tr('actions.deleteInstance')}
					</Button>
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
