<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { t } from '$lib/i18n/ns/admin-system';
	import { auth, authReady, isAdmin, isMockAuthActive } from '$lib/stores/auth';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import AdminLoginBrandingPanel from '$lib/components/admin/AdminLoginBrandingPanel.svelte';
	import AdminResourcePoliciesPanel from '$lib/components/admin/AdminResourcePoliciesPanel.svelte';
	import AdminEnrollmentPolicyPanel from '$lib/components/admin/AdminEnrollmentPolicyPanel.svelte';
	import AdminSecondFactorPolicyPanel from '$lib/components/admin/AdminSecondFactorPolicyPanel.svelte';
	import AdminEmailSettingsPanel from '$lib/components/admin/AdminEmailSettingsPanel.svelte';
	import AdminAptTemplatesPanel from '$lib/components/admin/AdminAptTemplatesPanel.svelte';
	import { t as apt } from '$lib/i18n/ns/gpu-package-requests';
	import { PageHeader, PageShell, SelectInput, Tabs } from '$lib/components/ui';

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const destinations = ['branding', 'infrastructure', 'enrollment', 'quotas', 'requests', 'email', 'security', 'apt'] as const;
	type Destination = typeof destinations[number];
	const selected = $derived(destinations.includes(page.url.searchParams.get('tab') as Destination)
		? page.url.searchParams.get('tab') as Destination : 'branding');
	const enrollmentSelected = $derived(selected === 'enrollment' || selected === 'quotas' || selected === 'requests');
	const tabs = $derived(destinations.map(value => ({ value, label: value === 'apt' ? apt('template.admin') : t(`settings.tab.${value}`),
		dataTour: `admin-settings-tab-${value}`,
		panelId: value === 'branding' || value === 'infrastructure' || value === 'email' || value === 'security' || value === 'apt' ? `settings-${value}-panel` : 'settings-enrollment-panel' })));
	function selectDestination(value: string) {
		const url = new URL(page.url.href);
		url.searchParams.set('tab', value);
		void goto(url, { reset: false });
	}
</script>

<PageShell>
	<PageHeader
		breadcrumb={t('settings.breadcrumb')}
		title={t('settings.title')}
		subtitle={t('settings.subtitle')}
	>
		{#snippet actions()}
			{#if !isMockAuthActive() && $authReady && $isAdmin}
				<TutorialStartButton tour="admin-settings" compactOnMobile />
			{/if}
		{/snippet}
	</PageHeader>

	<div class="settings-stack">
		<div data-tour="admin-settings-tabs">
			<div class="hidden md:block">
				<Tabs id="settings-tabs" value={selected} items={tabs} onchange={selectDestination} ariaLabel={t('settings.destinations')} />
			</div>
			<div class="md:hidden">
				<SelectInput value={selected} ariaLabel={t('settings.destinations')} onchange={(event) => selectDestination((event.currentTarget as HTMLSelectElement).value)}>
					{#each tabs as tab (tab.value)}<option value={tab.value}>{tab.label}</option>{/each}
				</SelectInput>
			</div>
		</div>
		<p class="settings-help" data-tour="admin-settings-help">{t('settings.draftHelp')}</p>
		<div id="settings-branding-panel" role="tabpanel" aria-labelledby="settings-tabs-branding" hidden={selected !== 'branding'}>
			<AdminLoginBrandingPanel {token} {projectId} />
		</div>
		<div id="settings-infrastructure-panel" role="tabpanel" aria-labelledby="settings-tabs-infrastructure" hidden={selected !== 'infrastructure'}>
			<AdminResourcePoliciesPanel {token} {projectId} />
		</div>
		<div id="settings-enrollment-panel" role="tabpanel" aria-labelledby={`settings-tabs-${selected}`} hidden={!enrollmentSelected}>
			<AdminEnrollmentPolicyPanel section={selected === 'quotas' ? 'quotas' : selected === 'requests' ? 'requests' : 'policy'} />
		</div>
		<div id="settings-email-panel" role="tabpanel" aria-labelledby="settings-tabs-email" hidden={selected !== 'email'}>
			<AdminEmailSettingsPanel />
		</div>
		<div id="settings-security-panel" role="tabpanel" aria-labelledby="settings-tabs-security" hidden={selected !== 'security'}>
			<AdminSecondFactorPolicyPanel />
		</div>
		{#if page.url.searchParams.get('tab') === 'apt' && $isAdmin && token && projectId}
			<div id="settings-apt-panel" role="tabpanel" aria-labelledby="settings-tabs-apt">
				{#key `${$auth.userId}:${projectId}`}<AdminAptTemplatesPanel {token} {projectId} />{/key}
			</div>
		{/if}
	</div>
</PageShell>

<style>
	.settings-stack {
		display: grid;
		gap: 0.5rem;
	}

	.settings-help {
		margin: 0;
		max-width: 65ch;
		font-size: 0.875rem;
		line-height: 1.6;
		color: var(--color-ink-2);
	}
</style>
