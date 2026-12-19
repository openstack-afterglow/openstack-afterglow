<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import { onMount, untrack } from 'svelte';
  import type { PackageIdentity } from '$lib/api/palimpsestPackages';
  import { MAX_HUB_DOWNLOAD_BYTES, hubDownloadCommand, sameHubIdentity } from '$lib/api/palimpsestHub';
  import { createPalimpsestHubController } from '$lib/stores/palimpsestHubController.svelte';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import { projectPermissions, serviceCapabilities } from '$lib/stores/servicePermissions';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import { t } from '$lib/i18n/ns/palimpsest-hub';
  import Card from '$lib/components/ui/Card.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import TableShell from '$lib/components/ui/TableShell.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
  import { coalesceReload } from '$lib/utils/coalesceReload';
  import type { HubLayer } from '$lib/api/palimpsestHub';
  import type { HubBuild, HubExport } from '$lib/api/palimpsestHub';
  import type { HubFilters } from '$lib/api/palimpsestHub';
  import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
  import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
  import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
  import { t as commonText } from '$lib/i18n/ns/common';

  let { identity }: { identity: PackageIdentity | null } = $props();
  const hub = createPalimpsestHubController(() => identity);
  let localSearch = $state('');
  let nativeFilters = $state<HubFilters>({});
  // Several column conditions applied together query the Hub once with the final filters.
  const queryNativeFilters = coalesceReload(() => void hub.setFilters(nativeFilters));
  function setNativeFilter<Key extends keyof HubFilters>(key: Key, value: HubFilters[Key] | undefined) {
    if (nativeFilters[key] === value) return;
    const next = { ...nativeFilters };
    if (value === undefined) delete next[key];
    else next[key] = value;
    nativeFilters = next;
    queryNativeFilters();
  }
  const columns = $derived<TableColumn<HubLayer>[]>([
    { key: 'name', label: t('name'), value: row => row.name,
      filterMode: 'single', filterFreeValue: true,
      filterOptions: () => [...new Set((hub.inventory ?? []).map(row => row.name))].map(value => ({ value, label: value, count: null })),
      filterSelection: () => nativeFilters.name ? [nativeFilters.name] : null,
      onFilterChange: values => { if (!values || values.length === 1) setNativeFilter('name', values?.[0]); } },
    { key: 'kind', label: t('filter.kind'), value: row => row.kind,
      filterMode: 'single', filterOptions: () => ['cloud-image', 'squashfs'].map(value => ({ value, label: value, count: null })),
      filterSelection: () => nativeFilters.kind ? [nativeFilters.kind] : null,
      onFilterChange: values => { if (!values || values.length === 1) setNativeFilter('kind', values?.[0] as HubFilters['kind']); } },
    { key: 'arch', label: t('filter.arch'), value: row => row.arch,
      filterMode: 'single', filterOptions: () => ['x86_64', 'aarch64'].map(value => ({ value, label: value, count: null })),
      filterSelection: () => nativeFilters.arch ? [nativeFilters.arch] : null,
      onFilterChange: values => { if (!values || values.length === 1) setNativeFilter('arch', values?.[0] as HubFilters['arch']); } },
    { key: 'format', label: t('filter.format'), value: row => row.disk_format,
      filterMode: 'single', filterOptions: () => ['raw', 'qcow2', 'vmdk', 'vdi', 'vhd', 'vhdx'].map(value => ({ value, label: value, count: null })),
      filterSelection: () => nativeFilters.disk_format ? [nativeFilters.disk_format] : null,
      onFilterChange: values => { if (!values || values.length === 1) setNativeFilter('disk_format', values?.[0] as HubFilters['disk_format']); } },
    { key: 'size', label: t('size'), value: row => row.size_bytes, format: (_value, row) => bytes(row.size_bytes) },
    { key: 'digest', label: t('digest'), value: row => row.blob_digest,
      filterMode: 'single', filterFreeValue: true,
      filterOptions: () => (hub.inventory ?? []).map(row => ({ value: row.blob_digest, label: row.blob_digest, count: null })),
      filterSelection: () => nativeFilters.digest_prefix ? [nativeFilters.digest_prefix] : null,
      onFilterChange: values => { if (!values || values.length === 1) setNativeFilter('digest_prefix', values?.[0]); } },
  ]);
  const view = createTableView({ rows: () => hub.inventory ?? [], columns: () => columns, search: () => localSearch,
    searchable: row => [row.name, row.kind, row.arch ?? '', row.disk_format ?? '', row.blob_digest], locale: intlLocale });
  let buildSearch = $state(''), exportSearch = $state('');
  const buildColumns = $derived<TableColumn<HubBuild>[]>([
    { key: 'name', label: t('name'), value: row => row.name },
    { key: 'status', label: commonText('table.status'), value: row => row.status },
    { key: 'created', label: t('jobs.created'), value: row => timestampInstant(row.created_at), format: (_value, row) => timestamp(row.created_at) },
    { key: 'size', label: t('size'), value: row => row.output_size_bytes, format: (_value, row) => bytes(row.output_size_bytes) },
  ]);
  const buildView = createTableView({ rows: () => hub.builds ?? [], columns: () => buildColumns, search: () => buildSearch, locale: intlLocale });
  const exportColumns = $derived<TableColumn<HubExport>[]>([
    { key: 'name', label: t('name'), value: row => row.source_name },
    { key: 'status', label: commonText('table.status'), value: row => row.status },
    { key: 'created', label: t('jobs.created'), value: row => timestampInstant(row.created_at), format: (_value, row) => timestamp(row.created_at) },
    { key: 'size', label: t('size'), value: row => row.size_bytes, format: (_value, row) => bytes(row.size_bytes) },
  ]);
  const exportView = createTableView({ rows: () => hub.exports ?? [], columns: () => exportColumns, search: () => exportSearch, locale: intlLocale });
  let autoRefresh = $state(false);
  let copyNotice = $state<'copied' | 'copyFailed' | null>(null);
  const permissionReady = $derived(!!$projectPermissions.permissions && !$projectPermissions.loading && !$projectPermissions.error);
  const verifiedActor = $derived(permissionReady ? hub.me : null);
  const anyBusy = $derived(Object.values(hub.busy).some(Boolean));
  const cli = $derived.by(() => {
    if (!hub.detail) return '';
    try { return hubDownloadCommand(hub.detail); } catch { return ''; }
  });
  const urls = new Set<string>();
  let previousOwner = '';
  $effect(() => {
    const owner = identity ? `${identity.projectId}:${identity.userId}` : '';
    if (owner !== previousOwner) {
      previousOwner = owner;
      untrack(() => { localSearch = ''; buildSearch = ''; exportSearch = ''; nativeFilters = {}; void hub.setFilters({}); view.reset(); buildView.reset(); exportView.reset(); });
    }
  });

  $effect(() => {
    identity?.token; identity?.projectId; identity?.userId;
    untrack(() => { copyNotice = null; hub.bindIdentity(); });
  });
  $effect(() => {
    $projectPermissions; $serviceCapabilities;
    untrack(() => hub.syncCapabilities());
  });
  createAutoRefresh(async () => { if (autoRefresh) await hub.refresh(true); }, {
    storageKey: 'palimpsest-hub-artifacts', defaultInterval: 30, invokeOnMount: false,
  });
  onMount(() => {
    return () => {
      // The shared scheduler owns visibility/offline listeners and its timer.
      hub.dispose();
      for (const url of urls) URL.revokeObjectURL(url);
    };
  });
  function timestampInstant(value: string | number | null | undefined): number | null {
    if (value === null || value === undefined || value === '') return null;
    // Hub DATETIME rows serialize UTC without an offset; explicit offsets and epochs already identify an instant.
    const instant = typeof value === 'string' ? Date.parse(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(value) ? `${value}Z` : value) : value;
    return Number.isFinite(instant) ? instant : null;
  }
  function timestamp(value: string | number | null | undefined) {
    const instant = timestampInstant(value);
    return instant === null ? t('unknown') : new Date(instant).toLocaleString(intlLocale());
  }
  function bytes(value: number | null | undefined) {
    if (value === null || value === undefined || !Number.isFinite(value) || value < 0) return t('unknown');
    if (value < 1024) return `${value.toLocaleString(intlLocale())} B`;
    const unit = value >= 1024 ** 3 ? 3 : value >= 1024 ** 2 ? 2 : 1;
    return `${(value / 1024 ** unit).toLocaleString(intlLocale(), { maximumFractionDigits: 1 })} ${['B', 'KiB', 'MiB', 'GiB'][unit]}`;
  }
  async function copyDigest() {
    const actor = identity ? { ...identity } : null;
    const digest = hub.detail?.blob_digest;
    if (!digest || !hub.canInventory) return;
    try {
      await navigator.clipboard.writeText(digest);
      if (sameHubIdentity(actor, identity) && hub.detail?.blob_digest === digest) copyNotice = 'copied';
    } catch {
      if (sameHubIdentity(actor, identity) && hub.detail?.blob_digest === digest) copyNotice = 'copyFailed';
    }
  }
  async function saveDownload() {
    const actor = identity ? { ...identity } : null;
    const layer = hub.detail;
    if (!layer || !hub.canDownload) return;
    const blob = await hub.download();
    if (!blob || !sameHubIdentity(actor, identity) || !hub.canDownload || hub.detail?.blob_digest !== layer.blob_digest) return;
    const url = URL.createObjectURL(blob); urls.add(url);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${layer.blob_digest.slice(7)}.${layer.kind === 'squashfs' ? 'squashfs' : layer.disk_format || 'blob'}`;
    anchor.click();
    setTimeout(() => { URL.revokeObjectURL(url); urls.delete(url); }, 1000);
  }
</script>

{#snippet inventoryState()}
  {#if hub.errors.inventory}
<Alert>{hub.errors.inventory}</Alert><Button variant="secondary" size="sm" disabled={hub.busy.inventory} onclick={() => hub.loadInventory()}>{t('retry')}</Button>
  {:else if hub.busy.inventory && !hub.inventory}<LoadingState variant="surface" label={t('loading')} />
  {:else if hub.inventory?.length}<p class="text-sm text-ink-2" role="status">{commonText('table.noMatches')}</p>
  {:else if hub.inventory}<Alert tone="neutral">{t('empty')}</Alert>
  {/if}
{/snippet}


<section class="space-y-4 min-w-0" aria-label={t('heading')}>
  <Card surface="base">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="min-w-0 space-y-2">
        <h2 class="text-sm font-semibold text-ink-0">{t('heading')}</h2>
        <p class="text-sm text-ink-2">{t('description')}</p>
        {#if verifiedActor}<p class="text-xs text-ink-2 break-all">{verifiedActor.project_name} · <code>{verifiedActor.project_id}</code> · <code>{verifiedActor.user_id}</code></p>{/if}
      </div>
      <Button variant="secondary" size="sm" disabled={!identity || !permissionReady || anyBusy} onclick={() => hub.refresh(true)}>{t('refresh')}</Button>
    </div>
    <label class="mt-4 flex items-center gap-2 text-xs text-ink-2">
      <input type="checkbox" bind:checked={autoRefresh} disabled={!identity || !permissionReady} />{t('autoRefresh')}
    </label>
  </Card>
  {#if !identity}
    <Alert tone="info">{t('noIdentity')}</Alert>
  {:else if $projectPermissions.error}
    <Alert>{t('permissions.error')} {$projectPermissions.error}</Alert>
  {:else if !permissionReady}
    <Alert tone="info">{t('permissions.pending')}</Alert>
  {:else if hub.errors.me}
    <Alert>{hub.errors.me}</Alert>
    <Button variant="secondary" size="sm" disabled={anyBusy} onclick={() => hub.refresh(true)}>{t('retry')}</Button>
  {:else if hub.busy.me || !hub.me}
    <LoadingState variant="section" label={t('loading')} />
  {:else}
    <section class="space-y-3 min-w-0" aria-label={t('inventory')}>
      <h3 class="text-sm font-semibold">{t('inventory')}</h3>
      {#if !hub.canInventory}
        <Alert tone="warning">{t('denied')}</Alert>
      {:else}
        <RegexSearch id="hub-artifact-regex" bind:value={localSearch} />
        <p class="text-xs text-ink-2">{commonText('table.mixedScope')}</p>
        <p class="text-xs text-ink-2">{t('filter.help')}</p>
        <TableViewControls {view} class={hub.inventory?.length ? 'lg:hidden' : ''} />
        <p class="text-xs text-ink-2">{hub.observed.inventory ? t('observed', { time: timestamp(hub.observed.inventory) }) : t('neverObserved')}</p>
        {#if hub.errors.inventory && view.rows.length}<Alert>{hub.errors.inventory}</Alert><Button variant="secondary" size="sm" disabled={hub.busy.inventory} onclick={() => hub.loadInventory()}>{t('retry')}</Button>{/if}
        {#if hub.busy.inventory && hub.inventory?.length}<LoadingState variant="inline" label={t('loading')} />{/if}
        {#if hub.inventory}
          <p class="text-xs text-ink-2">{t('page', { start: hub.offset, count: hub.inventory.length })}</p>
        {/if}
            <ResponsiveTable>{#snippet cards()}{#if !view.rows.length}{@render inventoryState()}{/if}{#each view.rows as row (row.blob_digest)}<CompactResourceCard selected={hub.selected === row.blob_digest}>
              <h3 class="text-sm font-medium">{row.name}</h3><p class="text-xs"><code>{row.kind}</code> · {bytes(row.size_bytes)}</p>
              {#snippet details()}<p class="text-xs">{t('filter.arch')}: <code>{row.arch ?? '—'}</code></p><p class="text-xs">{t('filter.format')}: <code>{row.disk_format ?? '—'}</code></p><p class="text-xs break-all">{t('digest')}: <code>{row.blob_digest}</code></p>{/snippet}
              {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => { copyNotice = null; void hub.openDetail(row.blob_digest); }}>{t('details')}</Button>{/snippet}
            </CompactResourceCard>{/each}{/snippet}
            <TableShell><table><thead><tr>{#each view.columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}<th>{t('details')}</th></tr></thead><tbody>
            	{#if !view.rows.length}<TablePlaceholderRow colspan={view.columns.length + 1}>{@render inventoryState()}</TablePlaceholderRow>{/if}
              {#each view.rows as row (row.blob_digest)}<tr data-selected={hub.selected === row.blob_digest}><td>{row.name}</td><td><code>{row.kind}</code></td><td><code>{row.arch ?? '—'}</code></td><td><code>{row.disk_format ?? '—'}</code></td><td>{bytes(row.size_bytes)}</td><td><code title={row.blob_digest}>{row.blob_digest.slice(0, 19)}…</code></td><td><Button variant="secondary" size="sm" onclick={() => { copyNotice = null; void hub.openDetail(row.blob_digest); }}>{t('details')}</Button></td></tr>{/each}
            </tbody></table></TableShell>
            </ResponsiveTable>
        <div class="flex flex-wrap gap-2"><Button variant="secondary" size="sm" disabled={hub.offset === 0 || hub.busy.inventory} onclick={() => hub.page(-1)}>{t('previous')}</Button><Button variant="secondary" size="sm" disabled={!hub.hasNext || hub.busy.inventory} onclick={() => hub.page(1)}>{t('next')}</Button></div>
        {#if hub.selected}
          <Card surface="base">
            <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-sm font-semibold">{t('details')}</h3><Button variant="ghost" size="sm" onclick={() => hub.closeDetail()}>{t('close')}</Button></div>
            {#if hub.busy.detail}<LoadingState variant={hub.detail ? 'inline' : 'section'} label={t('loading')} />{/if}
            {#if hub.errors.detail}<Alert class="mt-3">{hub.errors.detail}</Alert><Button variant="secondary" size="sm" onclick={() => hub.openDetail(hub.selected!)}>{t('retry')}</Button>{/if}
            {#if hub.detail}
              {@const item = hub.detail}
              <div class="space-y-3 mt-3">
                <h4 class="text-sm font-semibold break-all">{item.name}</h4>
                <code class="block text-xs break-all select-all">{item.blob_digest}</code>
                <div class="flex flex-wrap gap-2"><Button variant="secondary" size="sm" onclick={copyDigest}>{t('copy')}</Button><Button variant="secondary" size="sm" disabled={!hub.canDownload || hub.busy.download || item.size_bytes > MAX_HUB_DOWNLOAD_BYTES} onclick={saveDownload}>{#if hub.busy.download}<LoadingState variant="control" label={t('download.busy')} />{:else}{t('download')}{/if}</Button></div>
                {#if copyNotice}<p role="status" class="text-xs text-ink-2">{t(copyNotice)}</p>{/if}
                {#if !hub.canDownload}<Alert tone="warning">{t('denied')}</Alert>{/if}
                {#if hub.errors.download}<Alert>{hub.errors.download}</Alert>{/if}
                <p class="text-xs text-ink-2">{t('download.limit')}</p>
                {#if cli}<pre class="overflow-x-auto text-xs select-all">{cli}</pre>{:else}<Alert tone="warning">{t('error.unsupported')}</Alert>{/if}
                <Alert tone={item.chain_complete ? 'info' : 'warning'}>{item.chain_complete ? t('chain.complete') : t('chain.incomplete')}</Alert>
                <dl class="grid grid-cols-1 gap-3 text-xs md:grid-cols-2">
                  {#each ['kind', 'media_type', 'disk_format', 'arch', 'os_variant', 'ubuntu_base', 'python_version', 'project_id', 'created_by', 'parent_digest', 'base_image_digest', 'config_digest', 'chain_id'] as key}
                    <div class="min-w-0"><dt class="text-ink-2"><code>{key}</code></dt><dd class="break-all"><code>{String(item[key as keyof typeof item] ?? t('unknown'))}</code></dd></div>
                  {/each}
                  <div><dt class="text-ink-2">{t('size')}</dt><dd>{bytes(item.size_bytes)}</dd></div><div><dt class="text-ink-2">{t('jobs.created')}</dt><dd>{timestamp(item.created_at)}</dd></div><div><dt class="text-ink-2"><code>is_published</code></dt><dd>{item.is_published ? t('published') : t('private')}</dd></div>
                </dl>
                <h4 class="text-xs font-semibold">{t('chain.ancestors')}</h4>
                {#if item.ancestors.length}<ol class="space-y-2 text-xs">{#each item.ancestors as digest}<li class="break-all"><code>{digest}</code></li>{/each}</ol>{:else}<p class="text-xs text-ink-2">{t('chain.none')}</p>{/if}
                <details><summary class="text-xs cursor-pointer">{t('config')}</summary><pre class="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(item.config_json, null, 2)}</pre></details>
              </div>
            {/if}
          </Card>
        {/if}
      {/if}
    </section>
    <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Card surface="base">
        <section class="space-y-3" aria-label={t('builds')}>
          <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-sm font-semibold">{t('builds')}</h3><Button variant="ghost" size="sm" disabled={!hub.canBuilds || hub.busy.builds} onclick={() => hub.loadBuilds()}>{t('refresh')}</Button></div>
          <p class="text-xs text-ink-2">{hub.observed.builds ? t('observed', { time: timestamp(hub.observed.builds) }) : t('neverObserved')}</p>
          {#if !hub.canBuilds}<Alert tone="warning">{t('denied')}</Alert>{:else}
            <RegexSearch id="hub-build-regex" bind:value={buildSearch} />
            <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
            <TableViewControls view={buildView} class="" />
            {#if hub.builds?.length && !buildView.rows.length}<p class="text-sm text-ink-2">{commonText('table.noMatches')}</p>{/if}
            {#if hub.errors.builds}<Alert>{hub.errors.builds}</Alert>{/if}
            {#if hub.busy.builds}<LoadingState variant={hub.builds ? 'inline' : 'section'} label={t('loading')} />{/if}
            {#if hub.builds?.length === 0}<p class="text-xs text-ink-2">{t('jobs.empty')}</p>{/if}
            {#if hub.builds}<ul class="space-y-3">{#each buildView.rows as job (job.id)}<li class="border-t border-line pt-3 space-y-2">
              <div class="flex flex-wrap justify-between gap-2"><span class="text-sm break-all">{job.name}</span><StatusChip status={job.status} /></div>
              <p class="text-xs text-ink-2">{t('jobs.noMetrics')}</p>
              <details><summary class="text-xs cursor-pointer"><code>{job.id}</code></summary><dl class="mt-2 space-y-2 text-xs"><div><dt>{t('jobs.created')}</dt><dd>{timestamp(job.created_at)}</dd></div><div><dt>{t('jobs.started')}</dt><dd>{timestamp(job.started_at)}</dd></div><div><dt>{t('jobs.completed')}</dt><dd>{timestamp(job.completed_at)}</dd></div><div><dt><code>output_size_bytes</code></dt><dd>{bytes(job.output_size_bytes)}</dd></div><div><dt><code>output_digest</code></dt><dd class="break-all"><code>{job.output_digest ?? t('unknown')}</code></dd></div><div><dt>{t('jobs.error')}</dt><dd class="break-all">{job.error_code ?? t('unknown')}</dd></div></dl></details>
            </li>{/each}</ul>{/if}
          {/if}
        </section>
      </Card>
      <Card surface="base">
        <section class="space-y-3" aria-label={t('exports')}>
          <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="text-sm font-semibold">{t('exports')}</h3><Button variant="ghost" size="sm" disabled={!hub.canInventory || hub.busy.exports} onclick={() => hub.loadExports()}>{t('refresh')}</Button></div>
          <p class="text-xs text-ink-2">{hub.observed.exports ? t('observed', { time: timestamp(hub.observed.exports) }) : t('neverObserved')}</p>
          {#if !hub.canInventory}<Alert tone="warning">{t('denied')}</Alert>{:else}
            <RegexSearch id="hub-export-regex" bind:value={exportSearch} />
            <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
            <TableViewControls view={exportView} class="" />
            {#if hub.exports?.length && !exportView.rows.length}<p class="text-sm text-ink-2">{commonText('table.noMatches')}</p>{/if}
            {#if hub.errors.exports}<Alert>{hub.errors.exports}</Alert>{/if}
            {#if hub.busy.exports}<LoadingState variant={hub.exports ? 'inline' : 'section'} label={t('loading')} />{/if}
            {#if hub.exports?.length === 0}<p class="text-xs text-ink-2">{t('jobs.empty')}</p>{/if}
            {#if hub.exports}<ul class="space-y-3">{#each exportView.rows as job (job.id)}<li class="border-t border-line pt-3 space-y-2">
              <div class="flex flex-wrap justify-between gap-2"><span class="text-sm break-all">{job.source_name}</span><StatusChip status={job.status} /></div>
              <p class="text-xs text-ink-2">{Number.isFinite(job.progress_pct) && job.progress_pct >= 0 && job.progress_pct <= 100 ? `${job.progress_pct.toLocaleString(intlLocale())}%` : t('jobs.noMetrics')}</p>
              <details><summary class="text-xs cursor-pointer"><code>{job.id}</code></summary><dl class="mt-2 space-y-2 text-xs"><div><dt>{t('jobs.created')}</dt><dd>{timestamp(job.created_at)}</dd></div><div><dt>{t('jobs.started')}</dt><dd>{timestamp(job.started_at)}</dd></div><div><dt>{t('jobs.completed')}</dt><dd>{timestamp(job.completed_at)}</dd></div><div><dt><code>target_disk_format</code></dt><dd><code>{job.target_disk_format}</code></dd></div><div><dt>{t('size')}</dt><dd>{bytes(job.size_bytes)}</dd></div><div><dt><code>blob_digest</code></dt><dd class="break-all"><code>{job.blob_digest ?? t('unknown')}</code></dd></div><div><dt>{t('jobs.error')}</dt><dd class="break-all">{job.error_code ?? t('unknown')}{#if job.error_message} · {job.error_message}{/if}</dd></div></dl></details>
            </li>{/each}</ul>{/if}
          {/if}
        </section>
      </Card>
    </div>
  {/if}
</section>
