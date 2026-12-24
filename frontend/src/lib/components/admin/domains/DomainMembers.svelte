<script lang="ts">
  import { untrack } from 'svelte';
  import { domainsApi, type DomainCandidate } from '$lib/api/domains';
  import { ApiError } from '$lib/api/client';
  import { auth } from '$lib/stores/auth';
  import { t } from '$lib/i18n/ns/domain-admin';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import DomainInviteModal from './DomainInviteModal.svelte';

  // DomainScope keys this subtree by verified identity and domain, not bearer refresh.
  let { domainId, enabled }: { domainId: string; enabled: boolean } = $props();
  let members = $state<DomainCandidate[]>([]);
  let loading = $state(true);
  let error = $state('');
  let invited = $state(false);
  let inviting = $state(false);
  let revision = $state(0);
  let generation = 0;

  $effect(() => {
    const domain = domainId;
    revision;
    const request = ++generation;
    loading = true; error = '';
    domainsApi.members(domain, untrack(() => ({ token: $auth.token ?? undefined, projectId: $auth.projectId ?? undefined }))).then(result => {
      if (request === generation) members = result.items;
    }).catch(reason => {
      if (request === generation) error = reason instanceof ApiError ? reason.message : t('users.loadFailed');
    }).finally(() => { if (request === generation) loading = false; });
    return () => { generation++; };
  });
</script>

<section class="space-y-4" aria-busy={loading}>
  <div class="flex flex-wrap items-center justify-between gap-2">
    <h2 class="text-lg font-semibold text-ink-0">{t('tabs.members')}</h2>
    <div class="flex flex-wrap gap-2">
      <Button size="sm" disabled={!enabled || !$auth.isSystemAdmin} onclick={() => { invited = false; inviting = true; }}>{t('invite.action')}</Button>
      <Button variant="ghost" size="sm" disabled={loading} onclick={() => { revision++; }}>{t('actions.refresh')}</Button>
    </div>
  </div>
  {#if invited}<Alert tone="success">{t('invite.done')}</Alert>{/if}
  {#if error}<Alert>{error}</Alert>{/if}
  {#if loading && !members.length}<LoadingState variant="section" label={t('state.loading')} />
  {:else}
    <ul class="divide-y divide-line">
      {#each members as user (user.id)}
        <li class="py-2 text-sm text-ink-1">
          <p class="break-words">{user.name}{user.email ? ` · ${user.email}` : ''}</p>
          <p class="break-all font-mono text-xs text-ink-2">{user.id}{user.domain_id === domainId ? '' : ` · ${t('invite.external')}`}</p>
        </li>
      {/each}
    </ul>
  {/if}
</section>
{#if inviting}
  <DomainInviteModal {domainId} onClose={() => { inviting = false; }} onInvited={() => { inviting = false; invited = true; revision++; }} />
{/if}
