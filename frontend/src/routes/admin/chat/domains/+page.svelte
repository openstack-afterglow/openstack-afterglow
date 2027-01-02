<script lang="ts">
	import { auth, logoutInProgress } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import AdminDomainStats from '$lib/components/admin/chat/AdminDomainStats.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as statsT } from '$lib/i18n/ns/chat-studio';
</script>

<svelte:head><title>{statsT('adminDomainStats.title')} · Lumen</title></svelte:head>
<PageShell>
	<PageHeader breadcrumb="Lumen" title={statsT('adminDomainStats.title')} subtitle={statsT('adminDomainStats.subtitle')} />
	{#if $authDisplayContext.ready && !$logoutInProgress && $auth.isSystemAdmin}
		{#key $authDisplayContext.key}
			<AdminDomainStats scopeKey={$authDisplayContext.key} />
		{/key}
	{:else}
		<Alert flat tone="danger">{t('domainBilling.adminDenied')}</Alert>
	{/if}
</PageShell>
