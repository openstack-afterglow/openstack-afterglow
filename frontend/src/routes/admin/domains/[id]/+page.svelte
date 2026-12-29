<script lang="ts">
  import SpaceFeatureNotice from '$lib/components/SpaceFeatureNotice.svelte';
  import { isSeparatedKind } from '$lib/stores/separatedSpace';
  import { page } from '$app/state';
  import DomainScope from '$lib/components/admin/domains/DomainScope.svelte';
  import DomainManagers from '$lib/components/admin/domains/DomainManagers.svelte';
  import DomainMembers from '$lib/components/admin/domains/DomainMembers.svelte';
  import DomainMonitoring from '$lib/components/admin/domains/DomainMonitoring.svelte';
  import DomainBudgetEditor from '$lib/components/admin/domains/DomainBudgetEditor.svelte';
  import ComputePoolPanel from '$lib/components/iam/ComputePoolPanel.svelte';
  import VpnReservedRangesPanel from '$lib/components/iam/VpnReservedRangesPanel.svelte';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import { goto } from '$app/navigation';
  import Tabs from '$lib/components/ui/Tabs.svelte';
  import { t } from '$lib/i18n/ns/domain-admin';

  const id = $props.id();
  const sections = ['overview', 'members', 'managers', 'observation', 'compute', 'vpn', 'budget'] as const;
  const observationAnchors = ['#domain-observation-summary', '#domain-resource-observations', '#domain-request-observations'];
  const requested = $derived(page.url.searchParams.get('tab') ?? (observationAnchors.includes(page.url.hash) ? 'observation' : 'overview'));
  function select(value: string) {
    const url = new URL(page.url);
    url.searchParams.set('tab', value);
    url.hash = '';
    void goto(url, { keepFocus: true, noScroll: true });
  }
</script>

<DomainScope initialDomainId={page.params.id}>
  {#snippet children(domainId, domainName, domain)}
    {@const items = sections.filter(key => key === 'overview' || !isSeparatedKind(domain.kind))
      .map(value => ({ value, label: t(`tabs.${value}`), panelId: `${id}-panel-${value}` }))}
    {@const active = items.find(item => item.value === requested)?.value ?? 'overview'}
    <PageShell>
      <h1 class="mb-3 break-words text-xl font-semibold text-ink-0">{domainName}</h1>
      <Tabs {id} {items} value={active} onchange={select} ariaLabel={t('scope.domain')} />
    </PageShell>
    {#if isSeparatedKind(domain.kind) && requested !== 'overview' && sections.some(tab => tab === requested)}
      <SpaceFeatureNotice />
    {:else}
    {#each items as item (item.value)}
      <div role="tabpanel" id={item.panelId} aria-labelledby={`${id}-${item.value}`} hidden={active !== item.value} tabindex="0">
        {#if active === item.value}
          {#if active === 'overview'}
            <PageShell>
              <h2 class="text-lg font-semibold text-ink-0">{t('tabs.overview')}</h2>
              <p class="break-all text-sm text-ink-1">{domainId} · {domain.enabled ? t('state.enabled') : t('state.disabled')}</p>
              {#if domain.description}<p class="text-sm text-ink-2">{domain.description}</p>{/if}
            </PageShell>
          {:else if active === 'members'}
            <PageShell><DomainMembers {domainId} enabled={domain.enabled} /></PageShell>
          {:else if active === 'managers'}
            <PageShell><DomainManagers {domainId} enabled={domain.enabled} /></PageShell>
          {:else if active === 'observation'}
            <DomainMonitoring {domainId} {domainName} />
          {:else if active === 'compute'}
            <PageShell><ComputePoolPanel {domainId} adminMode /></PageShell>
          {:else if active === 'vpn'}
            <PageShell><VpnReservedRangesPanel {domainId} adminMode /></PageShell>
          {:else}
            <DomainBudgetEditor {domainId} />
          {/if}
        {/if}
      </div>
    {/each}
    {/if}
  {/snippet}
</DomainScope>
