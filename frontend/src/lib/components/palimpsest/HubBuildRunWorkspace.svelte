<script lang="ts">
  import { onDestroy, tick, untrack } from 'svelte';
  import { t } from '$lib/i18n/ns/palimpsest-hub-run';
  import { t as imageText } from '$lib/i18n/ns/palimpsest-hub';
  import { t as common } from '$lib/i18n/ns/common';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import type { HubBuildIntent, HubBuildKind, HubImageJob, HubRunOwner, HubRunInstance, HubRunAction, HubVisibility } from '$lib/api/palimpsestHubRun';
  import { confirmDialog, dialogState } from '$lib/stores/confirm.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Card from '$lib/components/ui/Card.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import SelectInput from '$lib/components/ui/SelectInput.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import TextInput from '$lib/components/ui/TextInput.svelte';
  import { createHubRunController } from './hubRunController.svelte';
  import { minimumBoot, runnableJob } from './hubRunRules';

  let { owner, active, canRead, canWrite, isCurrent = () => true }: {
    owner: HubRunOwner; active: boolean; canRead: boolean; canWrite: boolean; isCurrent?: () => boolean;
  } = $props();
  // The parent keys this component by the logical session owner.
  const hub = createHubRunController(untrack(() => owner), () => canRead && isCurrent(), () => canWrite, () => active);
  $effect(() => { active; canRead; canWrite; untrack(() => hub.bind(active && canRead, canWrite)); });
  onDestroy(() => { cancelConfirmation(); hub.dispose(); });

  const kindOptions = ['registry', 'dockerfile', 'git'] as const;
  const audiences = ['private', 'internal', 'public'] as const;
  const digestPattern = 'sha256:[0-9a-f]{64}';
  const buildNamePattern = '[a-z0-9][a-z0-9.+\\-]{0,63}';
  const vmNamePattern = '[a-zA-Z0-9][a-zA-Z0-9_.\\-]{0,63}';
  let kind = $state<HubBuildKind>('registry');
  let visibility = $state('internal');
  let lifecycle = $state('dev');
  let source = $state('job');
  let jobId = $state('');
  let imageId = $state('');
  let boot = $state<number | undefined>(9);
  let writable = $state<number | undefined>(8);
  let buildError = $state('');
  let runError = $state('');
  let confirmationId = $state<number | null>(null);
  const confirming = $derived(confirmationId !== null);
  $effect(() => {
    if (!active || !canRead || !canWrite || !isCurrent()) untrack(cancelConfirmation);
  });
  let buildErrorTarget = $state<HTMLParagraphElement>();
  let runErrorTarget = $state<HTMLParagraphElement>();
  const buildHeading = 'hub-run-build-heading';
  const runHeading = 'hub-run-launch-heading';
  const images = $derived(hub.options?.images ?? []);
  const image = $derived(images.find(row => row.id === imageId));
  const bootMinimum = $derived(minimumBoot(image, writable || 0));
  $effect(() => {
    const minimum = bootMinimum;
    untrack(() => { if (boot !== undefined && boot < minimum) boot = minimum; });
  });
  const sortedJobs = $derived(hub.jobs.toSorted((a, b) => b.created_at.localeCompare(a.created_at)));
  const sortedInstances = $derived(hub.instances.toSorted((a, b) => b.created_at.localeCompare(a.created_at)));
  const completed = $derived(sortedJobs.filter(runnableJob));
  const chosenJob = $derived(completed.find(job => job.id === jobId));
  const unavailable = $derived(!images.length || !hub.options?.flavors.length || !hub.options?.networks.length);
  const truncated = $derived(hub.options && Object.values(hub.options.truncated).some(Boolean));

  const formData = (event: SubmitEvent) => new FormData(event.currentTarget as HTMLFormElement);
  const field = (data: FormData, name: string) => String(data.get(name) ?? '');
  function focusError(target: HTMLElement | undefined) {
    void tick().then(() => { if (isCurrent() && target?.isConnected) target.focus(); });
  }
  function build(event: SubmitEvent) {
    event.preventDefault();
    const data = formData(event);
    const shared = {
      name: field(data, 'name').trim(), os_family: field(data, 'os_family').trim(), os_version: field(data, 'os_version').trim(),
      visibility: field(data, 'visibility') as HubVisibility,
    };
    buildError = '';
    if (!shared.os_family || !shared.os_version) { buildError = t('validation.os'); focusError(buildErrorTarget); return; }
    let intent: HubBuildIntent;
    if (kind === 'registry') {
      const reference = field(data, 'reference').trim();
      if (!reference) { buildError = t('validation.reference'); focusError(buildErrorTarget); return; }
      intent = { kind, body: { ...shared, reference } };
    } else if (kind === 'git') {
      const repo_url = field(data, 'repo_url').trim();
      const url = URL.canParse(repo_url) ? new URL(repo_url) : null;
      if (!url || url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) {
        buildError = t('validation.gitUrl'); focusError(buildErrorTarget); return;
      }
      intent = { kind, body: { ...shared, repo_url, revision: field(data, 'revision'),
        dockerfile_path: field(data, 'dockerfile_path').trim() || 'Dockerfile', context_subdir: field(data, 'context_subdir').trim() || '.',
      } };
    } else {
      const dockerfile = field(data, 'dockerfile');
      if (!dockerfile.trim() || new TextEncoder().encode(dockerfile).length > 1024 ** 2) {
        buildError = t('validation.dockerfile'); focusError(buildErrorTarget); return;
      }
      const target = field(data, 'target').trim();
      const context_digest = field(data, 'context_digest').trim();
      const args = new Map<string, string>();
      for (const line of field(data, 'build_args').split(/\r?\n/).filter(Boolean)) {
        const separator = line.indexOf('=');
        const name = line.slice(0, separator);
        const value = line.slice(separator + 1);
        if (separator < 1 || !/^[A-Za-z_][A-Za-z0-9_]{0,127}$/.test(name) || args.has(name)
          || args.size >= 64 || new TextEncoder().encode(value).length > 4096) {
          buildError = t('validation.args'); focusError(buildErrorTarget); return;
        }
        args.set(name, value);
      }
      intent = { kind, body: { ...shared, dockerfile, ...(target && { target }), ...(context_digest && { context_digest }),
        ...(args.size && { build_args: Object.fromEntries(args) }),
      } };
    }
    void hub.admit('build', intent);
  }

  function run(event: SubmitEvent) {
    event.preventDefault();
    const data = formData(event);
    const job = source === 'job' ? chosenJob : undefined;
    const layer_digests = source === 'job' ? job?.output_digests ?? [] : field(data, 'layer_digests').split(/\s+/).filter(Boolean);
    runError = '';
    if (!layer_digests.length || layer_digests.length > 128 || layer_digests.some(digest => !/^sha256:[0-9a-f]{64}$/.test(digest))) {
      runError = t(source === 'job' ? 'validation.job' : 'validation.digests'); focusError(runErrorTarget); return;
    }
    const boot_gib = Number(field(data, 'boot_gib'));
    const writable_gib = Number(field(data, 'writable_gib'));
    if (!image || !hub.options || !Number.isInteger(writable_gib) || writable_gib < 1 || writable_gib > hub.options.limits.max_writable_gib
      || !Number.isInteger(boot_gib) || boot_gib < minimumBoot(image, writable_gib) || boot_gib > hub.options.limits.max_boot_gib) {
      runError = t('validation.disk'); focusError(runErrorTarget); return;
    }
    const key_name = field(data, 'key_name');
    void hub.admit('run', {
      name: field(data, 'name'), lifecycle: field(data, 'lifecycle') === 'service' ? 'service' : 'dev',
      ...(job && { image_job_id: job.id }), layer_digests, image_id: image.id, flavor_id: field(data, 'flavor_id'),
      network_id: field(data, 'network_id'), ...(key_name && { key_name }), boot_gib, writable_gib,
    });
  }

  function cancelConfirmation() {
    const request = confirmationId;
    confirmationId = null;
    if (request !== null && dialogState.requestId === request && dialogState.open) dialogState.reject();
  }

  async function action(row: HubRunInstance, operation: HubRunAction) {
    if (confirming) return;
    if (operation === 'delete' || operation === 'stop' || operation === 'removeVolume') {
      const key = operation === 'stop' && row.lifecycle === 'service' ? 'confirm.serviceStop' : `confirm.${operation}` as const;
      const result = confirmDialog(t(key, { name: row.name }), {
        confirmLabel: t(`action.${operation}`), ...(operation === 'delete' && { requiredText: row.name }),
      });
      const request = dialogState.requestId;
      confirmationId = request;
      try {
        if (!await result || confirmationId !== request) return;
      } finally {
        if (confirmationId === request) confirmationId = null;
      }
    }
    await hub.mutate(row.id, operation);
  }

  async function removeJob(row: HubImageJob) {
    if (confirming) return;
    const result = confirmDialog(t('confirm.deleteJob', { name: row.name }), {
      confirmLabel: t('action.delete'), requiredText: row.id,
    });
    const request = dialogState.requestId;
    confirmationId = request;
    try {
      if (!await result || confirmationId !== request) return;
    } finally {
      if (confirmationId === request) confirmationId = null;
    }
    await hub.removeJob(row.id);
  }
</script>

{#if canRead}
  <section class="space-y-4 min-w-0">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-base font-semibold">{t('heading')}</h2>
      <Button variant="secondary" disabled={hub.refreshing} onclick={() => hub.refresh()}>{common('autoRefresh.refresh')}</Button>
    </div>
    {#if hub.stopped}<Alert tone="info">{t('pollStopped')}</Alert>{/if}
    {#if hub.errors.identity}<Alert tone="danger">{hub.errors.identity}</Alert>
    {:else if !hub.me}<LoadingState variant="section" />
    {:else if !hub.me.capabilities.inventory}<Alert tone="warning">{t('denied')}</Alert>
    {:else}
      {#if !hub.canBuild && !hub.canWrite}<Alert tone="info">{t('readOnly')}</Alert>{/if}
      {#if hub.canBuild}
        <Card surface="base" class="space-y-3 min-w-0">
          <h3 id={buildHeading} class="text-sm font-semibold">{t('build')}</h3>
          <p class="text-sm text-ink-2">{t('buildHelp')}</p>
          <form method="post" aria-labelledby={buildHeading} onsubmit={build} class="space-y-3">
            <Field for="hub-build-kind" label={t('source')} required>
              <SelectInput id="hub-build-kind" name="kind" bind:value={kind} required>
                {#each kindOptions as option}<option value={option}>{t(`source.${option}`)}</option>{/each}
              </SelectInput>
            </Field>
            <div class="grid gap-3 md:grid-cols-2">
              {@render textField('build', 'name', t('name'), true, 64, buildNamePattern)}
              {@render textField('build', 'os_family', t('osFamily'), true, 128)}
              {@render textField('build', 'os_version', t('osVersion'), true, 128)}
              <Field for="hub-build-visibility" label={t('visibility')} required>
                <SelectInput id="hub-build-visibility" name="visibility" bind:value={visibility} required>
                  {#each audiences as audience}<option value={audience}>{t(`visibility.${audience}`)}</option>{/each}
                </SelectInput>
              </Field>
            </div>
            {#if kind === 'registry'}
              {@render textField('build', 'reference', t('reference'), true, 512)}
            {:else if kind === 'dockerfile'}
              {@render area('build', 'dockerfile', t('dockerfile'), true)}
              <div class="grid gap-3 md:grid-cols-2">
                {@render textField('build', 'target', t('target'), false, 128, '[A-Za-z0-9][A-Za-z0-9_.\\-]{0,127}')}
                {@render textField('build', 'context_digest', t('contextDigest'), false, 71, digestPattern)}
              </div>
              {@render area('build', 'build_args', t('buildArgs'), false, t('argsHelp'))}
            {:else}
              {@render textField('build', 'repo_url', t('repoUrl'), true, 2048, undefined, '', 'url')}
              {@render textField('build', 'revision', t('revision'), true, 40, '[A-Fa-f0-9]{40}')}
              <div class="grid gap-3 md:grid-cols-2">
                {@render textField('build', 'dockerfile_path', t('dockerfilePath'), true, 1024, undefined, 'Dockerfile')}
                {@render textField('build', 'context_subdir', t('contextDir'), true, 1024, undefined, '.')}
              </div>
            {/if}
            <p bind:this={buildErrorTarget} tabindex="-1" role="alert" class="text-state-danger-text text-sm" hidden={!buildError}>{buildError}</p>
            <Button type="submit" disabled={hub.busy.build || hub.cooldown.build || hub.reconcileAdmissions.build}>{t('submitBuild')}</Button>
          </form>
          {@render receipt('build')}
        </Card>
      {/if}

      <Card surface="base" class="space-y-3 min-w-0">
        <h3 class="text-sm font-semibold">{t('jobs')}</h3>
        {#if hub.errors.jobs}<Alert tone="danger">{hub.errors.jobs}</Alert>{:else if !hub.seenJobs}<LoadingState variant="inline" />{:else if !sortedJobs.length}<p class="text-sm text-ink-2">{t('noJobs')}</p>{/if}
        <ul class="divide-y divide-line">
          {#each sortedJobs as job (job.id)}
            <li class="space-y-2 py-3 min-w-0">
              <div class="flex flex-wrap items-center gap-2"><strong class="wrap-anywhere">{job.name}</strong><StatusChip status={job.status} /></div>
              <code class="block break-all text-xs">{job.id}</code>
              {#if hub.canRemoveJob(job)}
                <Button variant="danger-outline" size="sm" ariaLabel={`${t('action.delete')} · ${job.name} · ${job.id}`}
                  disabled={confirming || hub.busy[`job:${job.id}`] || hub.cooldown[`job:${job.id}`]} onclick={() => removeJob(job)}>{t('action.delete')}</Button>
              {/if}
              {@render receipt(`job:${job.id}`)}
              <details ontoggle={(event) => { if ((event.currentTarget as HTMLDetailsElement).open) void hub.jobDetail(job.id); }}>
                <summary>{t('details')} <span class="sr-only">{job.name}</span></summary>
                {#if hub.errors[`job:${job.id}`]}<Alert tone="danger">{hub.errors[`job:${job.id}`]}</Alert>{/if}
                <dl class="mt-2 space-y-2 text-sm">
                  {@render fact(t('requestId'), job.request_id)}
                  {@render fact(t('visibility'), t(`visibility.${job.visibility}`))}
                  {@render fact(t('publicationId'), job.published_image_id)}
                  {@render fact(t('errorCode'), job.error_code)}
                  {#if job.output_digests?.length}
                    <div><dt>{t('outputDigests')}</dt><dd><ol class="list-decimal ps-5 font-mono text-xs break-all">{#each job.output_digests as digest}<li>{digest}</li>{/each}</ol></dd></div>
                  {/if}
                </dl>
                {#if job.git}{@render jsonBlock(t('source.git'), job.git)}{/if}
                {#if job.result}{@render jsonBlock(t('jobResult'), job.result)}{/if}
                {#if job.devcontainer}{@render jsonBlock('devcontainer', job.devcontainer)}{/if}
              </details>
            </li>
          {/each}
        </ul>
      </Card>

      {#if hub.canWrite}
        <Card surface="base" class="space-y-3 min-w-0">
          <h3 class="text-sm font-semibold" id={runHeading}>{t('run')}</h3>
          <p class="text-sm text-ink-2">{t('runHelp')}</p>
          {#if hub.errors.options}<Alert tone="danger">{hub.errors.options}</Alert>{/if}
          {#if !hub.options && !hub.errors.options}<LoadingState variant="inline" />{/if}
          {#if hub.options}
            {#if truncated}<Alert tone="info">{t('truncated')}</Alert>{/if}
            {#if unavailable}<Alert tone="warning">{t('noOptions')}</Alert>{/if}
            <form method="post" aria-labelledby={runHeading} onsubmit={run} class="space-y-3">
              <Field for="hub-run-source" label={t('source')} required>
                <SelectInput id="hub-run-source" name="source" bind:value={source} required>
                  <option value="job">{t('jobSource')}</option><option value="digests">{t('outputDigests')}</option>
                </SelectInput>
              </Field>
              {#if source === 'job'}
                <Field for="hub-run-job" label={t('jobSource')} required>
                  <SelectInput id="hub-run-job" name="image_job_id" bind:value={jobId} required>
                    <option value="">{t('choose')}</option>
                    {#each completed as job (job.id)}<option value={job.id}>{job.name} · {job.id}</option>{/each}
                  </SelectInput>
                </Field>
                {#if chosenJob}<ol class="list-decimal ps-5 font-mono text-xs break-all">{#each chosenJob.output_digests ?? [] as digest}<li>{digest}</li>{/each}</ol>{/if}
              {:else}
                {@render area('run', 'layer_digests', t('outputDigests'), true, t('digestsHelp'))}
              {/if}
              <div class="grid gap-3 md:grid-cols-2">
                {@render textField('run', 'name', t('name'), true, 64, vmNamePattern)}
                <Field for="hub-run-lifecycle" label={t('lifecycle')} required>
                  <SelectInput id="hub-run-lifecycle" name="lifecycle" bind:value={lifecycle} required>
                    <option value="dev">{t('dev')}</option><option value="service">{t('service')}</option>
                  </SelectInput>
                </Field>
                <Field for="hub-run-image" label={t('bootImage')} required>
                  <SelectInput id="hub-run-image" name="image_id" bind:value={imageId} required>
                    <option value="">{t('choose')}</option>
                    {#each images as item (item.id)}<option value={item.id}>{item.name || item.id} · {item.disk_format}</option>{/each}
                  </SelectInput>
                </Field>
                <Field for="hub-run-flavor" label={t('flavor')} required>
                  <SelectInput id="hub-run-flavor" name="flavor_id" required>
                    <option value="">{t('choose')}</option>
                    {#each hub.options.flavors as item (item.id)}<option value={item.id}>{item.name || item.id} · {item.vcpus} vCPU · {item.ram_mib} MiB</option>{/each}
                  </SelectInput>
                </Field>
                <Field for="hub-run-network" label={t('network')} required>
                  <SelectInput id="hub-run-network" name="network_id" required>
                    <option value="">{t('choose')}</option>
                    {#each hub.options.networks as item (item.id)}<option value={item.id}>{item.name || item.id} · {item.id}</option>{/each}
                  </SelectInput>
                </Field>
                <Field for="hub-run-key" label={t('key')}>
                  <SelectInput id="hub-run-key" name="key_name">
                    <option value="">{t('noKey')}</option>
                    {#each hub.options.key_names as name (name)}<option value={name}>{name}</option>{/each}
                  </SelectInput>
                </Field>
                <Field for="hub-run-writable" label={t('writableGiB')} required>
                  <input class="hub-control" id="hub-run-writable" name="writable_gib" type="number" min="1" max={hub.options.limits.max_writable_gib} bind:value={writable} required />
                </Field>
                <Field for="hub-run-boot" label={t('bootGiB')} help={t('bootMinimum', { size: bootMinimum })} required>
                  <input class="hub-control" id="hub-run-boot" name="boot_gib" type="number" min={bootMinimum} max={hub.options.limits.max_boot_gib} bind:value={boot} aria-describedby="hub-run-boot-message" required />
                </Field>
              </div>
              <p bind:this={runErrorTarget} tabindex="-1" role="alert" class="text-state-danger-text text-sm" hidden={!runError}>{runError}</p>
              <Button type="submit" disabled={unavailable || !!hub.errors.options || hub.busy.run || hub.cooldown.run || hub.reconcileAdmissions.run}>{t('submitRun')}</Button>
            </form>
          {/if}
          {@render receipt('run')}
        </Card>
      {/if}

      <Card surface="base" class="space-y-3 min-w-0">
        <h3 class="text-sm font-semibold">{t('instances')}</h3>
        {#if hub.errors.instances}<Alert tone="danger">{hub.errors.instances}</Alert>{:else if !hub.seenInstances}<LoadingState variant="inline" />{:else if !sortedInstances.length}<p class="text-sm text-ink-2">{t('noInstances')}</p>{/if}
        <ul class="divide-y divide-line">
          {#each sortedInstances as row (row.id)}
            <li class="space-y-2 py-3 min-w-0">
              <div class="flex flex-wrap items-center gap-2"><strong class="wrap-anywhere">{row.name}</strong><StatusChip status={row.status} /><span class="text-xs break-all">{row.provider_phase}</span></div>
              <code class="block break-all text-xs">{row.id}</code>
              <div class="flex flex-wrap gap-2">
                <Button variant="secondary" size="sm" ariaLabel={`${t('checkProvider')} · ${row.name}`} onclick={() => hub.checkInstance(row.id)}>{t('checkProvider')}</Button>
                {#if row.server_id && !['deleted', 'deleting'].includes(row.status)}
                  <Button variant="secondary" size="sm" ariaLabel={`${t('connection')} · ${row.name}`} onclick={() => hub.connection(row.id)}>{t('connection')}</Button>
                {/if}
                {#each hub.actions(row) as operation (operation)}
                  <Button variant={['delete', 'removeVolume', 'stop'].includes(operation) ? 'danger-outline' : 'secondary'} size="sm"
                    ariaLabel={`${t(`action.${operation}`)} · ${row.name}`} disabled={confirming || hub.actionLocked(row.id)} onclick={() => action(row, operation)}>{t(`action.${operation}`)}</Button>
                {/each}
              </div>
              {@render receipt(row.id)}
              {#if hub.errors[`instance:${row.id}`]}<Alert tone="danger">{hub.errors[`instance:${row.id}`]}</Alert>{/if}
              {#if hub.errors[`connection:${row.id}`]}<Alert tone="danger">{hub.errors[`connection:${row.id}`]}</Alert>{/if}
              {#if hub.connections[row.id]}{@render jsonBlock(t('connection'), hub.connections[row.id], true)}{/if}
              <details>
                <summary>{t('details')} <span class="sr-only">{row.name}</span></summary>
                <dl class="mt-2 space-y-2 text-sm">
                  {@render fact(t('requestId'), row.request_id)}
                  {@render fact(t('lifecycle'), t(row.lifecycle))}
                  {@render fact(t('serverId'), row.server_id)}
                  {@render fact(t('volumeId'), row.boot_volume_id)}
                  {@render fact(t('jobId'), row.image_job_id)}
                  {@render fact(t('errorCode'), row.error_code)}
                  {@render fact(t('trustExpiry'), hub.renewals[row.id] ? new Date(hub.renewals[row.id]).toLocaleString(intlLocale()) : null)}
                </dl>
                {#if row.result}{@render jsonBlock(t('firstResult'), row.result)}{/if}
                {#if row.resume_result}{@render jsonBlock(t(row.status === 'resumed' ? 'previousResumeResult' : 'resumeResult'), row.resume_result)}{/if}
                {#if row.restart}{@render jsonBlock(t('restart'), row.restart)}{/if}
              </details>
            </li>
          {/each}
        </ul>
      </Card>
    {/if}
  </section>
{/if}

{#snippet receipt(id: string)}
  {@const notice = hub.notices[id]}
  <div role="status" class="space-y-1 break-words text-sm">
    {#if notice}
      <p>{t(notice.result)}</p>
      {#if notice.id}<code class="block break-all text-xs">{notice.id}</code>{/if}
      {#if notice.reason && notice.reason !== 'unknown'}<p class="text-ink-2">{imageText(`images.reason.${notice.reason}`)}</p>{/if}
      {#if notice.detail}<p class="text-ink-2">{notice.detail}</p>{/if}
    {/if}
    {#if hub.cooldown[id]}<p>{t('cooldown')}</p>{/if}
  </div>
{/snippet}

{#snippet textField(group: string, name: string, label: string, required: boolean, maxlength: number, pattern?: string, value = '', type: 'text' | 'url' = 'text')}
  {@const id = `hub-${group}-${name}`}
  <Field for={id} {label} {required}><TextInput {id} {name} {type} {required} {maxlength} {pattern} {value} autocomplete="off" /></Field>
{/snippet}

{#snippet area(group: string, name: string, label: string, required: boolean, help?: string)}
  {@const id = `hub-${group}-${name}`}
  <Field for={id} {label} {required} {help}>
    <textarea class="hub-control resize-y font-mono" {id} {name} {required} rows="4" autocapitalize="none" spellcheck={false} aria-describedby={help ? `${id}-message` : undefined}></textarea>
  </Field>
{/snippet}

{#snippet fact(label: string, value: string | null | undefined)}
  {#if value}<div><dt class="font-medium">{label}</dt><dd class="break-all">{value}</dd></div>{/if}
{/snippet}

{#snippet jsonBlock(label: string, value: unknown, open = false)}
  <details class="mt-2" {open}>
    <summary>{label}</summary>
    <pre class="whitespace-pre-wrap break-all text-xs">{JSON.stringify(value, null, 2)}</pre>
  </details>
{/snippet}

<style>
  .hub-control {
    width: 100%; min-height: var(--control-height); border: 1px solid var(--color-line-2);
    border-radius: var(--radius-md); color: var(--color-ink-0); background: var(--color-surface-input);
    padding: 0.375rem 0.75rem; font-size: var(--type-body);
  }
  .hub-control:focus-visible { box-shadow: var(--focus-ring); }
  @media (pointer: coarse) { .hub-control { min-height: var(--control-touch-height); } }
</style>
