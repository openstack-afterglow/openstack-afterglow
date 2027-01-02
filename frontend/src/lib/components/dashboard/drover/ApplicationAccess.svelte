<script lang="ts">
  import { applicationText, t } from '$lib/i18n/ns/drover-pages';

  let { template, installed = false }: { template: { id: string }; installed?: boolean } = $props();
  // Service names come from the fixed release names in Drover's manifests.
  const commands: Record<string, string> = {
    'argo-cd': 'kubectl -n drover-argo-cd port-forward svc/argocd-server 8080:443',
    ray: 'kubectl -n drover-ray port-forward svc/ray-cluster-head-svc 8265:8265',
    slurm: 'kubectl -n drover-slurm exec deploy/slurm-login-main -it -- bash',
  };
  const access = $derived(applicationText(template, 'access'));
  const command = $derived(Object.hasOwn(commands, template.id) ? commands[template.id] : undefined);
</script>

{#if access || installed}
  <div class="space-y-2 text-sm text-ink-2">
    {#if installed}<h4 class="font-semibold text-ink-0">{t('apps.accessHeading')}</h4>{/if}
    {#if template.id === 'github-actions' && installed}
      <p>{t('apps.githubSetup')}</p>
    {:else}
      <p>{t('apps.clusterOnly')}</p>
      {#if access}<p>{access}</p>{/if}
    {/if}
    {#if command}<code class="block break-all rounded-lg bg-surface-sunken px-3 py-2 font-mono text-xs text-ink-1">{command}</code>{/if}
  </div>
{/if}
