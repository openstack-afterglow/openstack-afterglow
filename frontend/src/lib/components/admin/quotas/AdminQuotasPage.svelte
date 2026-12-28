<script lang="ts">
	import { goto } from '$app/navigation';
	import { get } from 'svelte/store';
	import { auth, authReady, projectSwitching, logoutInProgress } from '$lib/stores/auth';
	import { gpuQuotaRequests } from '$lib/api/gpuQuotaRequests';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import Tabs from '$lib/components/ui/Tabs.svelte';
	import DomainQuotaList from '$lib/components/admin/quotas/DomainQuotaList.svelte';
	import DomainQuotaDetail from '$lib/components/admin/quotas/DomainQuotaDetail.svelte';
	import GpuRequestsTab from '$lib/components/admin/quotas/GpuRequestsTab.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	let { tab = 'quotas', domain = '', project = '' }: { tab?: string; domain?: string; project?: string } = $props();
	const active = $derived(tab === 'gpu' ? 'gpu' : 'quotas');
	// Everything below is mounted again when the signed-in scope changes.
	const owner = $derived(!$auth.token || !$auth.isSystemAdmin || !$authReady || $projectSwitching || $logoutInProgress ? ''
		: JSON.stringify([$auth.sessionId, $auth.userId, $auth.identityDomainId, $auth.domainId, $auth.projectId]));
	let openCount = $state('');
	let counting = 0;

	/** The review queue answers one page of 50; a longer queue is shown as "50+". */
	async function countOpen() {
		const current = ++counting, started = owner;
		openCount = '';
		if (!started) return;
		const valid = () => current === counting && owner === started;
		try {
			const requests = gpuQuotaRequests(true, { token: () => get(auth).token ?? '', projectId: () => get(auth).projectId ?? undefined, isCurrent: valid, canSubmit: () => false });
			const page = await requests.list('pending');
			if (valid()) openCount = `${page.items.length.toLocaleString(intlLocale())}${page.next_cursor ? '+' : ''}`;
		} catch {
			// Unknown is shown as no number, never as zero; the tab itself reports the failure.
		}
	}
	$effect(() => { void owner; void countOpen(); });
</script>

<PageShell>
	<PageHeader breadcrumb={t('quotaPage.breadcrumb')} title={t('quotaPage.title')} />
	<Tabs
		id="admin-quota-tabs"
		ariaLabel={t('quotaPage.tabsLabel')}
		value={active}
		class="mb-4"
		items={[
			{ value: 'quotas', label: t('quotaPage.tabQuotas'), panelId: 'admin-quota-panel' },
			{ value: 'gpu', label: openCount ? t('quotaPage.tabGpuCount', { count: openCount }) : t('quotaPage.tabGpu'), panelId: 'admin-quota-panel' }
		]}
		onchange={(value) => { void goto(value === 'gpu' ? '/admin/quotas?tab=gpu' : '/admin/quotas', { keepFocus: true, noScroll: true }); }}
	/>
	<div id="admin-quota-panel" role="tabpanel" aria-labelledby={`admin-quota-tabs-${active}`}>
		{#if owner}
			{#key owner}
				{#if active === 'gpu'}<GpuRequestsTab onReviewed={countOpen} />
				{:else if domain}{#key domain}<DomainQuotaDetail domainId={domain} {project} />{/key}
				{:else}<DomainQuotaList />{/if}
			{/key}
		{/if}
	</div>
</PageShell>
