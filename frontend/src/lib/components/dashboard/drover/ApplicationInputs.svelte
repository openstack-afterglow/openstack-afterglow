<script lang="ts">
  import { onDestroy, untrack } from 'svelte';
  import { applicationText, t } from '$lib/i18n/ns/drover-pages';
  import { defaultInputs, validInputs, type ApplicationTemplate, type InputValue } from '$lib/api/k3sApplications';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import SelectInput from '$lib/components/ui/SelectInput.svelte';
  import TextareaInput from '$lib/components/ui/TextareaInput.svelte';
  import TextInput from '$lib/components/ui/TextInput.svelte';

  import ApplicationAccess from './ApplicationAccess.svelte';

  // The parent keys this form by template and scope. Never hydrate write-only values.
  let { template, valid = $bindable(false) }: { template: ApplicationTemplate; valid?: boolean } = $props();
  let values = $state(defaultInputs(untrack(() => template)));
  let pem = $state('');
  let structured = $state<Record<string, string>>({});
  const uid = $props.id();
  const github = $derived(template.id === 'github-actions');
  const entries = $derived(Object.entries(template.input_schema.properties));
  const min = $derived(template.minimum);
  const githubLabels = {
    organization_url: 'apps.organization', runner_group: 'apps.runnerGroup', scale_set_name: 'apps.scaleSet',
    min_runners: 'apps.minRunners', max_runners: 'apps.maxRunners', container_mode: 'apps.containerMode',
    github_app_id: 'apps.appId', github_app_installation_id: 'apps.installationId', github_app_private_key: 'apps.privateKey',
  } as const;
  const githubHelp = {
    'apps.scaleSet': 'apps.scaleSetHelp', 'apps.maxRunners': 'apps.maxRunnersHelp', 'apps.appId': 'apps.appIdHelp',
    'apps.installationId': 'apps.installationIdHelp', 'apps.privateKey': 'apps.privateKeyHelp',
  } as const;
  type Copy = { label: Parameters<typeof t>[0]; help: Parameters<typeof t>[0] };
  const workerMemory: Copy = { label: 'apps.workerMemory', help: 'apps.workerMemoryHelp' };
  const fieldCopy: Record<string, Record<string, Copy>> = {
    'argo-cd': { server_replicas: { label: 'apps.serverReplicas', help: 'apps.serverReplicasHelp' } },
    ray: { worker_replicas: { label: 'apps.rayWorkers', help: 'apps.rayWorkersHelp' }, worker_memory: workerMemory },
    slurm: {
      worker_replicas: { label: 'apps.slurmWorkers', help: 'apps.slurmWorkersHelp' },
      worker_cpu: { label: 'apps.workerCpu', help: 'apps.workerCpuHelp' }, worker_memory: workerMemory,
    },
  };
  const copyFor = (key: string) => {
    const fields = Object.hasOwn(fieldCopy, template.id) ? fieldCopy[template.id] : {};
    return Object.hasOwn(fields, key) ? fields[key] : undefined;
  };
  const description = $derived(applicationText(template, 'description'));
  const requirements = $derived(applicationText(template, 'requirements'));
  const deleteData = $derived(applicationText(template, 'deleteData'));
  const serversOnly = $derived(min.agents === 0 && min.agent_cpu === 0 && min.agent_memory_mib === 0);
  function update(key: string, value: InputValue | undefined) {
    const next = { ...values };
    if (value === undefined || value === '') delete next[key];
    else next[key] = value;
    values = next;
  }
  function draft() { return pem ? { ...values, github_app_private_key: pem } : { ...values }; }
  function updateStructured(key: string, raw: string) {
    structured = { ...structured, [key]: raw };
    try { update(key, JSON.parse(raw) as InputValue); }
    catch { update(key, undefined); }
  }
  function validStructured() {
    return Object.entries(structured).every(([key, raw]) => !raw || Object.hasOwn(values, key));
  }
  $effect(() => { valid = validStructured() && validInputs(template, draft()); });
  export function take() {
    const inputs = draft();
    values = defaultInputs(template);
    pem = '';
    structured = {};
    valid = false;
    return inputs;
  }
  onDestroy(() => { values = {}; pem = ''; structured = {}; });
</script>

<div class="space-y-3">
  {#if description}<p class="text-sm text-ink-1">{description}</p>{/if}
  <p class="text-sm text-ink-2">{t(serversOnly ? 'apps.minimumServers' : 'apps.minimum', { ...min, serverCpu: min.server_cpu, serverMemory: min.server_memory_mib, agentCpu: min.agent_cpu, agentMemory: min.agent_memory_mib })}</p>
  {#if github}
    <p class="text-sm text-ink-2">{t('apps.githubSetup')}</p>
    <Alert tone="warning">{t('apps.publicWarning')}</Alert>
  {/if}
  {#if requirements}<p class="text-sm text-ink-2">{requirements}</p>{/if}
  <ApplicationAccess {template} />
  {#if template.id === 'slurm' && deleteData}<Alert tone="warning">{deleteData}</Alert>{/if}
  {#each entries as [key, field], index (key)}
    {@const id = `${uid}-${index}`}
    {@const known = github ? githubLabels[key as keyof typeof githubLabels] : undefined}
    {@const copy = copyFor(key)}
    {@const label = known ? t(known) : copy ? t(copy.label) : field.title ?? key}
    {@const knownHelp = known && Object.hasOwn(githubHelp, known) ? t(githubHelp[known as keyof typeof githubHelp]) : copy ? t(copy.help) : undefined}
    {@const required = template.input_schema.required?.includes(key) ?? false}
    {@const complex = field.type === 'array' || field.type === 'object'}
    {@const numeric = field.type === 'integer' || field.type === 'number'}
    {@const current = Object.hasOwn(values, key) ? values[key] : undefined}
    <Field {label} for={id} {required} help={knownHelp ?? field.description ?? (complex ? t('apps.jsonHelp') : undefined)}>
      {#if github && field.writeOnly && key === 'github_app_private_key'}
        <TextareaInput {id} masked bind:value={pem} {required} maxlength={field.maxLength} />
      {:else if complex}
        <TextareaInput {id} masked={field.writeOnly} {required} value={structured[key] ?? (current === undefined ? '' : JSON.stringify(current))}
          oninput={(event) => updateStructured(key, (event.currentTarget as HTMLTextAreaElement).value)} />
      {:else if !field.writeOnly && (field.enum || field.type === 'boolean')}
        {@const options = field.enum ?? [true, false]}
        <SelectInput {id} {required} value={current === undefined ? '' : String(options.findIndex(option => option === current))} onchange={(e) => {
          const index = (e.currentTarget as HTMLSelectElement).value;
          update(key, index === '' ? undefined : options[Number(index)]);
        }}>
          <option value="">{t('apps.choose')}</option>
          {#each options as option, i (i)}
            <option value={String(i)}>{typeof option === 'boolean' ? t(option ? 'apps.yes' : 'apps.no') : option}</option>
          {/each}
        </SelectInput>
      {:else}
        <TextInput {id} {required} type={field.writeOnly ? 'password' : numeric ? 'number' : 'text'}
          autocomplete={field.writeOnly ? 'new-password' : 'off'} spellcheck={false}
          value={current === undefined ? '' : String(current)} maxlength={field.maxLength}
          min={field.minimum} max={field.maximum} step={field.type === 'integer' ? 1 : undefined}
          oninput={(e) => {
            const raw = (e.currentTarget as HTMLInputElement).value;
            update(key, raw === '' ? undefined : numeric ? Number(raw) : field.type === 'boolean' ? raw === 'true' : raw);
          }} />
      {/if}
    </Field>
  {/each}
  {#if github && values.container_mode === 'dind'}
    <Alert tone="warning">{t('apps.dindWarning')}</Alert>
  {/if}
</div>
