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

	interface Props {
		instanceId: string;
		token?: string;
		projectId?: string;
		onClose?: () => void;
		onDeleted?: () => void;
	}

	let { instanceId, token, projectId, onClose, onDeleted }: Props = $props();

	const s = createDbInstanceDetailController({
		instanceId: () => instanceId,
		token: () => token,
		projectId: () => projectId,
		owner: () => $authDisplayContext.key,
		onDeleted: () => onDeleted?.(),
	});
	provideDbInstanceDetailController(s);
	let previousOwner = '';

	$effect(() => {
		const owner = JSON.stringify([instanceId, projectId, $authDisplayContext.key]);
		void token;
		if (instanceId) {
			untrack(() => {
				if (previousOwner !== owner) s.reset();
				previousOwner = owner;
				void s.loadAll();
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
		<div class="motion-stagger space-y-4">
			<div><DbInfoSection /></div>
			<div><DbConnectionSection /></div>
			<div><DbDatabasesSection /></div>
			<div><DbUsersSection /></div>
			<div><DbBackupsSection /></div>
		</div>
	{/if}
</div>
