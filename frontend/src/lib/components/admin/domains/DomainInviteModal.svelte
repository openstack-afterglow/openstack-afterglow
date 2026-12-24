<script lang="ts">
  import { onMount } from 'svelte';
  import { domainsApi, type DomainInviteOptions, type InviteAccess, type InviteRole } from '$lib/api/domains';
  import { ApiError } from '$lib/api/client';
  import { auth } from '$lib/stores/auth';
  import { t } from '$lib/i18n/ns/domain-admin';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import FormModal from '$lib/components/ui/FormModal.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
  import SelectInput from '$lib/components/ui/SelectInput.svelte';

  let { domainId, onClose, onInvited }: { domainId: string; onClose: () => void; onInvited: () => void } = $props();
  const id = $props.id();
  let options = $state<DomainInviteOptions | null>(null);
  let user = $state('');
  let access = $state<InviteAccess>('default_reader');
  let projects = $state<Array<{ project_id: string; role: InviteRole }>>([]);
  let saving = $state(false);
  let error = $state('');
  let live = true;
  const caller = () => ({ token: $auth.token ?? undefined, projectId: $auth.projectId ?? undefined });
  const userOptions = $derived((options?.users ?? []).map(row => ({
    value: row.id, label: row.name,
    description: [row.email, row.domain_name, row.joined ? t('invite.joined') : '', row.id].filter(Boolean).join(' · ')
  })));
  const free = $derived((options?.projects ?? []).filter(row => !projects.some(item => item.project_id === row.id)));
  const projectName = (value: string) => options?.projects.find(row => row.id === value)?.name ?? value;

  onMount(() => {
    void domainsApi.inviteOptions(domainId, caller()).then(result => {
      if (!live) return;
      options = result;
      if (!result.default_available) access = 'domain_only';
    }).catch(reason => { if (live) error = reason instanceof ApiError ? reason.message : t('users.loadFailed'); });
    return () => { live = false; };
  });

  function addProject(value: string) {
    if (value) projects.push({ project_id: value, role: 'project_reader' });
  }

  async function submit() {
    if (!user || saving) return;
    saving = true; error = '';
    try {
      await domainsApi.invite(domainId, { user_id: user, access, projects: $state.snapshot(projects) }, caller());
      if (live) onInvited();
    } catch (reason) {
      // Grants are additive, so an incomplete invitation is finished by sending it again.
      if (live) error = reason instanceof ApiError && reason.status > 0 && reason.status < 500
        ? t('invite.refused', { reason: reason.message }) : t('invite.incomplete');
    } finally { if (live) saving = false; }
  }
</script>

<FormModal open title={t('invite.title')} {onClose} submitting={saving}>
  <div class="space-y-4">
    {#if error}<Alert flat tone="danger">{error}</Alert>{/if}
    {#if !options}
      {#if !error}<LoadingState variant="section" label={t('state.loading')} />{/if}
    {:else}
      <Field for={`${id}-user`} label={t('invite.user')} help={t('invite.userHelp')} required>
        <SearchSelect id={`${id}-user`} value={user} options={userOptions} disabled={saving} ariaLabel={t('invite.user')} onchange={value => { user = value; }} />
      </Field>
      <fieldset class="space-y-2" disabled={saving}>
        <legend class="text-sm font-medium text-ink-1">{t('invite.access')}</legend>
        <label class="flex items-start gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-access`} value="default_reader" bind:group={access} disabled={!options.default_available} class="mt-1" />
          <span>{t('invite.defaultReader')}<span class="block text-ink-2">{t('invite.defaultReaderHelp')}</span></span></label>
        <label class="flex items-start gap-2 text-sm text-ink-1"><input type="radio" name={`${id}-access`} value="domain_only" bind:group={access} class="mt-1" />
          <span>{t('invite.domainOnly')}<span class="block text-ink-2">{t('invite.domainOnlyHelp')}</span></span></label>
      </fieldset>
      <fieldset class="space-y-2" disabled={saving}>
        <legend class="text-sm font-medium text-ink-1">{t('invite.projects')}</legend>
        {#each projects as item, index (item.project_id)}
          <div class="flex items-center gap-2">
            <span class="min-w-0 flex-1 break-words text-sm text-ink-1">{projectName(item.project_id)}</span>
            <SelectInput class="w-auto" bind:value={item.role} ariaLabel={`${projectName(item.project_id)} ${t('invite.role')}`} disabled={saving}>
              {#each options.project_roles as role (role)}<option value={role}>{t(`invite.roles.${role}`)}</option>{/each}
            </SelectInput>
            <Button variant="ghost" size="sm" ariaLabel={`${projectName(item.project_id)} ${t('invite.removeProject')}`} disabled={saving} onclick={() => { projects.splice(index, 1); }}>×</Button>
          </div>
        {/each}
        {#if free.length}
          {#key projects.length}
            <SearchSelect id={`${id}-project`} value="" options={free.map(row => ({ value: row.id, label: row.name, description: row.id }))} placeholder={t('invite.addProject')} ariaLabel={t('invite.addProject')} disabled={saving} onchange={addProject} />
          {/key}
        {/if}
      </fieldset>
    {/if}
  </div>
  {#snippet actions()}
    <Button variant="secondary" disabled={saving} onclick={onClose}>{t('actions.cancel')}</Button>
    <Button variant="primary" disabled={saving || !options || !user} ariaBusy={saving} onclick={submit}>{t('invite.submit')}</Button>
  {/snippet}
</FormModal>
