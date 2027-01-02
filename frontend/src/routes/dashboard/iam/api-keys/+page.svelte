<script lang="ts">
	import ManagerKeyInventory from '$lib/components/iam/ManagerKeyInventory.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as navT } from '$lib/i18n/ns/nav';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
</script>

<PageShell>
	<PageHeader breadcrumb={navT('sections.domainIam')} title={navT('items.iamApiKeys')} />
	{#if !$authReady || $projectSwitching}
		<LoadingState label={t('apiKeys.loading')} />
	{:else if !$logoutInProgress && $auth.isDomainManager && $auth.userId && $auth.domainId}
		{#if $authDisplayContext.ready}
			{#key $authDisplayContext.key}
				<ManagerKeyInventory scopeKey={$authDisplayContext.key} />
			{/key}
		{:else}
			<Alert tone="info">{t('keyInventory.chooseProject')}</Alert>
		{/if}
	{:else}
		<Alert tone="warning">{t('keyInventory.denied')}</Alert>
	{/if}
</PageShell>
