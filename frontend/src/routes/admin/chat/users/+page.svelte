<script lang="ts">
	import { page } from '$app/state';
	import { auth, logoutInProgress } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import AdminChatUserStatsPage from '$lib/components/admin/chat/AdminChatUserStatsPage.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as statsT } from '$lib/i18n/ns/chat-studio';
</script>

<svelte:head><title>{statsT('adminUserStats.title')} · Lumen</title></svelte:head>
{#if $authDisplayContext.ready && !$logoutInProgress && $auth.isSystemAdmin}
	{#key $authDisplayContext.key}
		<AdminChatUserStatsPage initialDomainId={page.url.searchParams.get('domain_id') ?? ''} />
	{/key}
{:else}
	<PageShell>
		<Alert flat tone="danger">{t('domainBilling.adminDenied')}</Alert>
	</PageShell>
{/if}
