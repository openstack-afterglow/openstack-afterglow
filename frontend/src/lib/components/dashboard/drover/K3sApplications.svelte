<script lang="ts">
  import { untrack } from 'svelte';
  import { applicationText, applicationTitle, t } from '$lib/i18n/ns/drover-pages';
  import { applicationStatus, applicationTemplates, changeApplication, tooSmall, unavailable, working,
    ApplicationHttpError, type ApplicationAction, type ApplicationInputs as Inputs, type ApplicationScope,
    type ApplicationStatus, type ApplicationTemplate } from '$lib/api/k3sApplications';
  import type { K3sCluster } from '$lib/types/k3s';
  import { confirmDialog } from '$lib/stores/confirm.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import ApplicationAccess from './ApplicationAccess.svelte';
  import ApplicationInputs from './ApplicationInputs.svelte';

  let { cluster, token, projectId, editable }: { cluster: K3sCluster; token?: string; projectId?: string; editable: boolean } = $props();
  let templates = $state<ApplicationTemplate[]>([]);
  let statuses = $state<Record<string, ApplicationStatus | null>>({});
  let failure = $state('');
  let catalogue = $state<'hidden' | 'loading' | 'error' | 'ready'>('hidden');
  let attempt = $state(0);
  let checking = $state(false);
  let pending = $state('');
  let editor = $state('');
  let valid = $state(false);
  let form = $state<{ take: () => Inputs }>();
  let scope: ApplicationScope | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const heading = $props.id();
  const states = { PENDING: 'apps.pending', INSTALLING: 'apps.installing', VERIFYING: 'apps.verifying', READY: 'apps.ready',
    FAILED: 'apps.failed', REMOVING: 'apps.removing', REMOVED: 'apps.removed' } as const;
  const steps: Record<string, string> = { queued: 'apps.pending', preflight: 'apps.preflight', prepare_guest: 'apps.prepare',
    'arc-controller': 'apps.controller', 'arc-runners': 'apps.runners', health_checks: 'apps.verifying',
    check_user_data: 'apps.checkData', remove_namespaces: 'apps.namespaces', complete: 'apps.complete' };

  function safeError(code: string | null) {
    switch (code) {
      case 'application_minimum_capacity': case 'application_minimum_nodes': return t('apps.tooSmall');
      case 'application_health_timeout': return t('apps.healthTimeout');
      case 'application_removal_timeout': return t('apps.removalTimeout');
      case 'application_data_present': return t('apps.dataPresent');
      case 'application_external_custom_resources': return t('apps.externalResources');
      case 'chart_download_failed': return t('apps.chartDownload');
      case 'chart_checksum_mismatch': return t('apps.chartChecksum');
      case 'invalid_application_inputs': return t('apps.invalid');
      case 'cluster_not_active': return t('apps.clusterInactive');
      case 'namespace_conflict': case 'helm_release_conflict': return t('apps.conflict');
      default: return t('apps.requestFailed');
    }
  }
  // Slurm always owns a state volume, so Drover would refuse every plain removal.
  const needsDataRemoval = (template: ApplicationTemplate, status: ApplicationStatus) =>
    template.id === 'slurm' || (status.state === 'FAILED' && status.error_code === 'application_data_present');
  function confirmRemoval(template: ApplicationTemplate, withData: boolean) {
    const name = applicationTitle(template);
    if (withData) {
      const message = [t('apps.confirmRemoveData', { name }), applicationText(template, 'deleteData')].filter(Boolean).join('\n\n');
      return confirmDialog(message, { confirmLabel: t('apps.removeData'), requiredText: name, requiredTextLabel: t('apps.typeName', { name }) });
    }
    const message = t('apps.confirmRemove', { name });
    return confirmDialog(applicationText(template, 'description') ? `${message}\n\n${t('apps.removeKeepsData')}` : message);
  }
  function hide() { catalogue = 'hidden'; templates = []; statuses = {}; editor = ''; failure = ''; }
  function rank(id: string) {
    const status = statuses[id];
    return working(status?.state) || status?.state === 'FAILED' ? 0 : status?.state === 'READY' ? 1 : 2;
  }
  const ordered = $derived(templates.toSorted((a, b) => rank(a.id) - rank(b.id)));
  function schedule(id: string, owner: ApplicationScope) {
    clearTimeout(timer);
    const ids = Object.keys(statuses).filter(template => working(statuses[template]?.state));
    if (!ids.length || owner.signal.aborted) return;
    timer = setTimeout(() => { void refresh(id, owner, ids); }, 3000);
  }
  async function refresh(id: string, owner: ApplicationScope, ids: string[]) {
    clearTimeout(timer);
    checking = true;
    try {
      const rows = await Promise.all(ids.map(async template => [template, await applicationStatus(id, template, { ...owner, token })] as const));
      if (owner.signal.aborted) return false;
      for (const [template, status] of rows) if (pending !== template) statuses[template] = status;
      if (failure === 'status') failure = '';
      schedule(id, owner);
      return true;
    } catch (error) {
      if (!owner.signal.aborted) {
        if (unavailable(error)) hide();
        else failure = 'status';
      }
      return false;
    } finally {
      if (!owner.signal.aborted) checking = false;
    }
  }
  $effect(() => {
    const id = cluster.id;
    // Registration can finish after the cluster first becomes visible.
    void cluster.status;
    const project = projectId;
    void editable;
    void attempt;
    const controller = new AbortController();
    const owner = { token: untrack(() => token), projectId: project, signal: controller.signal };
    scope = owner;
    hide();
    pending = '';
    checking = false;
    catalogue = 'loading';
    void (async () => {
      try {
        const items = await applicationTemplates(owner);
        if (owner.signal.aborted) return;
        if (!Array.isArray(items)) throw new Error('Invalid application catalogue');
        if (!items.length) { catalogue = 'ready'; return; }
        const loaded = await refresh(id, owner, items.map(item => item.id));
        // A temporary status failure keeps the section with a refresh action; denial and absence hide it.
        if (!owner.signal.aborted && (loaded || failure === 'status')) {
          templates = items;
          catalogue = 'ready';
        }
      } catch (error) {
        if (!owner.signal.aborted) catalogue = unavailable(error) ? 'hidden' : 'error';
      }
    })();
    return () => { controller.abort(); clearTimeout(timer); };
  });

  async function mutate(template: ApplicationTemplate, action: ApplicationAction) {
    const owner = scope;
    const id = cluster.id;
    if (!owner || owner.signal.aborted || checking || failure === 'status' || pending || !editable || cluster.status !== 'ACTIVE') return;
    if (action === 'install' && (!form || !valid || tooSmall(template, cluster.master_count, cluster.agent_count))) return;
    pending = template.id;
    failure = '';
    clearTimeout(timer);
    try {
      if ((action === 'remove' || action === 'removeWithData') && !await confirmRemoval(template, action === 'removeWithData')) return;
      if (owner.signal.aborted || !editable || cluster.status !== 'ACTIVE') return;
      const response = changeApplication(id, template.id, { ...owner, token }, action, action === 'install' ? form?.take() : undefined);
      editor = '';
      const status = await response;
      if (!owner.signal.aborted) statuses[template.id] = status;
    } catch (error) {
      if (!owner.signal.aborted) {
        if (unavailable(error)) hide();
        else failure = error instanceof ApplicationHttpError ? error.code ?? 'unknown' : 'unknown';
      }
    } finally {
      if (!owner.signal.aborted) { pending = ''; schedule(id, owner); }
    }
  }
</script>

{#if catalogue !== 'hidden'}
  <section class="my-4 space-y-3" aria-labelledby={heading}>
    <h2 id={heading} class="text-lg font-semibold text-ink-0">{t('apps.title')}</h2>
    {#if catalogue === 'loading'}
      <LoadingState variant="inline" label={t('apps.catalogueLoading')} />
    {:else if catalogue === 'error'}
      <Alert>
        {t('apps.catalogueError')}
        {#snippet actions()}<Button variant="secondary" onclick={() => attempt++}>{t('apps.retry')}</Button>{/snippet}
      </Alert>
    {:else if !templates.length}
      <p role="status" class="text-sm text-ink-2">{t('apps.catalogueEmpty')}</p>
    {/if}
    {#if failure}
      <Alert>{failure === 'status' ? t('apps.statusFailed') : safeError(failure)}</Alert>
    {/if}
    {#if templates.length}
      <Button variant="secondary" disabled={checking || !!pending} onclick={() => {
        if (scope) void refresh(cluster.id, scope, templates.map(item => item.id));
      }}>{t('apps.refresh')}</Button>
    {/if}
    {#each ordered as template (template.id)}
      {@const status = statuses[template.id]}
      {@const undersized = tooSmall(template, cluster.master_count, cluster.agent_count)}
      <article class="space-y-3 rounded-lg border border-line-2 p-4">
        <div class="flex flex-wrap items-center gap-2" aria-live="polite">
          <h3 class="font-medium text-ink-0">{applicationTitle(template)}</h3>
          {#if status}
            {#if working(status.state)}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
            <StatusChip status={Object.hasOwn(states, status.state) ? status.state : undefined} label={Object.hasOwn(states, status.state) ? t(states[status.state]) : t('apps.unknown')} />
          {:else}
            <span class="text-sm text-ink-2">{t(status === null ? 'apps.notInstalled' : 'apps.unknown')}</span>
          {/if}
        </div>
        {#if status?.step}
          {@const step = Object.hasOwn(steps, status.step) ? steps[status.step] as Parameters<typeof t>[0] : undefined}
          <p class="text-sm text-ink-2">{t('apps.step', { step: step ? t(step) : template.charts?.find(chart => chart.id === status.step)?.id ?? t('apps.unknown') })}</p>
        {/if}
        {#if status?.state === 'FAILED'}<Alert>{safeError(status.error_code)}</Alert>{/if}
        {#if status?.state === 'READY'}<ApplicationAccess {template} installed />{/if}
        {#if editable && cluster.status === 'ACTIVE' && status !== undefined && failure !== 'status'}
          {#if !status || status.state === 'REMOVED'}
            {#if editor === template.id}
              {#key template.id}
                <ApplicationInputs {template} bind:this={form} bind:valid />
              {/key}
              {#if undersized}<Alert>{t('apps.tooSmall')}</Alert>{/if}
              <div class="flex flex-wrap gap-2">
                <Button disabled={!valid || undersized || !!pending || checking} onclick={() => void mutate(template, 'install')}>{t('apps.install')}</Button>
                <Button variant="secondary" onclick={() => { editor = ''; valid = false; }}>{t('actions.cancel')}</Button>
              </div>
            {:else}
              <Button variant="secondary" disabled={!!pending || checking} onclick={() => { valid = false; editor = template.id; }}>{t('apps.install')}</Button>
            {/if}
          {:else if !working(status.state)}
            <div class="flex flex-wrap gap-2">
              {#if status.state === 'FAILED'}
                <Button variant="secondary" disabled={!!pending || checking} onclick={() => void mutate(template, 'retry')}>{t('apps.retry')}</Button>
              {/if}
              {#if needsDataRemoval(template, status)}
                <Button variant="danger-outline" disabled={!!pending || checking} onclick={() => void mutate(template, 'removeWithData')}>{t('apps.removeData')}</Button>
              {:else}
                <Button variant="danger-outline" disabled={!!pending || checking} onclick={() => void mutate(template, 'remove')}>{t('apps.remove')}</Button>
              {/if}
            </div>
          {/if}
        {/if}
      </article>
    {/each}
  </section>
{/if}
