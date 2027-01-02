<script lang="ts">
  import { untrack } from 'svelte';
  import { domainsApi, type DomainManagers, type DomainCandidate } from '$lib/api/domains';
  import { ApiError } from '$lib/api/client';
  import { auth } from '$lib/stores/auth';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import { isSystemAccount } from '$lib/utils/systemAccount';
  import { t } from '$lib/i18n/ns/domain-admin';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import Pill from '$lib/components/ui/Pill.svelte';
  import SearchSelect from '$lib/components/ui/SearchSelect.svelte';

  // DomainScope keys this subtree by verified authority and domain, not bearer refresh.
  let { domainId, enabled }: { domainId: string; enabled: boolean } = $props();
  const id = $props.id();
  let roster = $state<DomainManagers | null>(null);
  let directory = $state<DomainCandidate[] | null>(null);
  let choice = $state('');
  let error = $state('');
  let directoryError = $state('');
  let loading = $state(true);
  let loadingMembers = $state(false);
  let busy = $state(false);
  let revision = $state(0);
  let generation = 0;
  const role = $derived(roster?.roles.find(r => r.grantable && r.name === 'manager'));
  const managerIds = $derived(new Set(roster?.items.map(row => row.user_id)));
  const options = $derived((directory ?? []).filter(u => u.enabled && !isSystemAccount(u) && !managerIds.has(u.id))
    .map(u => ({ value: u.id, label: u.name, description: [u.id, u.email, u.domain_id].filter(Boolean).join(' · ') })));
  const authority = () => ({ token: $auth.token ?? undefined, projectId: $auth.projectId ?? undefined });

  $effect(() => {
    const domain = domainId;
    revision;
    const request = ++generation;
    roster = null; directory = null; choice = ''; loading = true; loadingMembers = false; busy = false; directoryError = '';
    domainsApi.managers(domain, untrack(authority)).then(result => {
      if (request === generation) roster = result;
    }).catch(reason => {
      if (request === generation) error = reason instanceof ApiError ? reason.message : t('managers.failed');
    }).finally(() => { if (request === generation) loading = false; });
    return () => { generation++; };
  });

  async function loadMembers() {
    if (loadingMembers || directory) return;
    const request = generation;
    loadingMembers = true; directoryError = '';
    try {
      const result = await domainsApi.members(domainId, authority());
      if (request !== generation) return;
      if (result.domain_id !== domainId) throw new Error();
      directory = result.items;
    } catch (reason) {
      if (request === generation) directoryError = reason instanceof ApiError ? reason.message : t('users.loadFailed');
    } finally { if (request === generation) loadingMembers = false; }
  }

  async function change(action: 'grant' | 'revoke' | 'owner', user: string) {
    if (!roster || !enabled || busy || loading || !$auth.isSystemAdmin) return;
    const row = roster.items.find(item => item.user_id === user);
    const candidate = options.find(item => item.value === user);
    if (action === 'grant' ? !candidate || !role : !row || isSystemAccount(row) || roster.owner_user_id === user) return;
    if (action === 'revoke' && !row?.direct) return;
    const request = generation;
    const label = t(action === 'owner' ? 'managers.makeOwner' : action === 'grant' ? 'managers.add' : 'managers.revoke');
    busy = true; error = '';
    try {
      if (!await confirmDialog(`${label}\n${domainId} · ${row?.user_name ?? candidate?.label} (${user})`, {
        confirmLabel: label, confirmVariant: action === 'revoke' ? 'danger' : 'primary'
      }) || request !== generation || !$auth.isSystemAdmin) return;
      if (action === 'grant') await domainsApi.grantManager(domainId, user, role!.id, authority());
      else if (action === 'revoke') await domainsApi.revokeManager(domainId, user, row!.role_id, authority());
      else await domainsApi.designateOwner(domainId, user, authority());
      if (request === generation) revision++;
    } catch (reason) {
      // A lost response need not mean the write failed. Read back before another action.
      if (request === generation) {
        const contention = reason instanceof ApiError && reason.status === 409 &&
          ['Another role change is in progress', 'Role graph wait expired; retry'].includes(reason.message);
        error = contention ? t('managers.roleBusy') : reason instanceof ApiError ? reason.message : t('managers.failed');
        revision++;
      }
    } finally { if (request === generation) busy = false; }
  }
</script>

<section aria-labelledby={`${id}-title`} class="space-y-3">
  <div class="flex flex-wrap items-center justify-between gap-2">
    <h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('managers.roster')}</h2>
    <Button variant="ghost" size="sm" disabled={loading || busy} onclick={() => { error = ''; revision++; }}>{t('actions.refresh')}</Button>
  </div>
  {#if error}<Alert>{error}</Alert>{/if}
  {#if loading}<LoadingState variant="section" label={t('state.loading')} />
  {:else if roster}
    <p class="text-sm text-ink-2">{t('managers.ownerHelp')}</p>
    {#if !roster.owner_user_id}<p class="text-sm text-ink-1">{t('managers.noOwner')}</p>{/if}
    <ul class="divide-y divide-line">
      {#each roster.items as row (row.user_id)}
        <li class="flex flex-wrap items-center justify-between gap-2 py-2">
          <span class="min-w-0 break-all text-sm text-ink-1">{row.user_name} · {row.user_id}
            {#if row.user_id === roster.owner_user_id}<Pill size="xs" tone="neutral">{t('managers.owner')}</Pill>{/if}
          </span>
          {#if enabled && row.user_id !== roster.owner_user_id && !isSystemAccount(row)}
            <div class="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" disabled={busy} onclick={() => change('owner', row.user_id)}>{t('managers.makeOwner')}</Button>
              {#if row.direct}<Button size="sm" variant="danger-outline" disabled={busy} onclick={() => change('revoke', row.user_id)}>{t('managers.revoke')}</Button>{/if}
            </div>
          {/if}
        </li>
      {:else}<li class="text-sm text-ink-2">{t('managers.none')}</li>{/each}
    </ul>
    {#if enabled && role && roster.default_project_id}
      <div class="flex flex-wrap items-end gap-3">
        <div class="w-full sm:w-80"><Field for={`${id}-user`} label={t('credentials.chooseUser')}>
          <SearchSelect id={`${id}-user`} value={choice} {options} loading={loadingMembers} disabled={busy} ariaLabel={t('credentials.chooseUser')} onopen={loadMembers} onchange={value => choice = value} />
        </Field></div>
        <Button variant="secondary" disabled={!choice || busy} onclick={() => change('grant', choice)}>{t('managers.add')}</Button>
      </div>
      {#if directoryError}<Alert>{directoryError}</Alert>{/if}
    {/if}
  {/if}
</section>
