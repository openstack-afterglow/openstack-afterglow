<script lang="ts">
  import { onDestroy, tick, untrack } from 'svelte';
  import { t } from '$lib/i18n/ns/palimpsest-hub';
  import { t as runText } from '$lib/i18n/ns/palimpsest-hub-run';
  import { t as commonText } from '$lib/i18n/ns/common';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import type { HubPublishedImage, HubRunOwner } from '$lib/api/palimpsestHubRun';
  import { confirmDialog, dialogState } from '$lib/stores/confirm.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Card from '$lib/components/ui/Card.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
  import TableControls from '$lib/components/ui/TableControls.svelte';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
  import { createPublishedImagesController, type ImageResult } from './publishedImagesController.svelte';

  let { owner, canRead, canWrite }: { owner: HubRunOwner; canRead: boolean; canWrite: boolean } = $props();
  // The parent keys this component by the logical session owner.
  const hub = createPublishedImagesController(untrack(() => owner), () => canRead, () => canWrite);
  let search = $state('');
  let marked = $state.raw<ReadonlySet<string>>(new Set());
  let confirmation = $state<number | null>(null);
  let resultTarget = $state<HTMLElement>();
  const maxNames = 10;

  $effect(() => { if (canRead) untrack(() => void hub.load()); });
  $effect(() => { if (!canRead || !canWrite) untrack(cancelConfirmation); });
  onDestroy(() => { cancelConfirmation(); hub.dispose(); });

  function cancelConfirmation() {
    const request = confirmation;
    confirmation = null;
    if (request !== null && dialogState.requestId === request && dialogState.open) dialogState.reject();
  }
  function created(value: string): string {
    // Hub DATETIME rows are UTC without an offset.
    const instant = Date.parse(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`);
    return Number.isFinite(instant) ? new Date(instant).toLocaleString(intlLocale()) : t('unknown');
  }
  const isMine = (row: HubPublishedImage) => hub.blocked(row) !== 'notYours';
  const columns = $derived<TableColumn<HubPublishedImage>[]>([
    { key: 'name', label: t('name'), value: row => row.name },
    { key: 'owner', label: t('images.owner'), value: row => t(isMine(row) ? 'images.mine' : 'images.others') },
    { key: 'visibility', label: runText('visibility'), value: row => runText(`visibility.${row.visibility}`) },
    { key: 'created', label: t('jobs.created'), value: row => row.created_at, format: (_value, row) => created(row.created_at) },
  ]);
  const ownFirst = $derived((hub.images ?? []).toSorted((a, b) => Number(isMine(b)) - Number(isMine(a))));
  const view = createTableView({ rows: () => ownFirst, columns: () => columns, search: () => search,
    searchable: row => [row.name, row.id], locale: intlLocale });
  const visible = $derived(canRead && hub.images ? view.rows : []);
  const deletable = $derived(visible.filter(row => hub.blocked(row) === null));
  // Rows hidden by a search or removed by a refresh are never deleted.
  const chosen = $derived(deletable.filter(row => marked.has(row.id)));
  const locked = $derived(hub.running || hub.loading || confirmation !== null);

  function toggle(id: string) {
    const next = new Set(marked);
    if (!next.delete(id)) next.add(id);
    marked = next;
  }
  function toggleAll() {
    marked = chosen.length === deletable.length ? new Set() : new Set(deletable.map(row => row.id));
  }
  async function remove(rows: HubPublishedImage[]) {
    if (locked || !rows.length) return;
    const names = rows.slice(0, maxNames).map(row => `• ${row.name}`);
    if (rows.length > maxNames) names.push(t('images.more', { count: rows.length - maxNames }));
    const result = confirmDialog(rows.length === 1
      ? t('images.confirm', { name: rows[0].name })
      : `${t('images.confirmMany', { count: rows.length })}\n\n${names.join('\n')}`, {
      confirmLabel: t('images.delete'), requiredText: rows.length === 1 ? rows[0].name : String(rows.length),
    });
    const request = dialogState.requestId;
    confirmation = request;
    try {
      if (!await result || confirmation !== request) return;
    } finally {
      if (confirmation === request) confirmation = null;
    }
    marked = new Set();
    const work = hub.remove(rows.map(row => row.id));
    // The pressed button is disabled or gone from here on; keep the keyboard position at the outcome.
    await tick();
    resultTarget?.focus();
    await work;
  }
  function resultText(row: ImageResult): string {
    return row.state === 'refused' || row.state === 'unknown' ? t(`images.reason.${row.reason}`) : t(`images.state.${row.state}`);
  }
</script>

<Card surface="base">
  <section class="space-y-3 min-w-0" aria-label={t('images.heading')}>
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="text-sm font-semibold text-ink-0">{t('images.heading')}</h2>
      <Button variant="secondary" size="sm" disabled={!canRead || locked} onclick={() => void hub.load()}>{t('refresh')}</Button>
    </div>
    <p class="text-sm text-ink-2">{t('images.description')}</p>
    {#if hub.results.length}
      <div bind:this={resultTarget} tabindex="-1" role="group" aria-label={t('images.results')} class="space-y-2 border-t border-line pt-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm font-semibold">{t('images.results')}</h3>
          {#if hub.running && hub.results.length > 1}<Button variant="secondary" size="sm" onclick={() => hub.stop()}>{t('images.stop')}</Button>{/if}
        </div>
        {#if hub.running}<p class="text-xs text-ink-2" role="status">{t(hub.rateLimited ? 'images.rateWait' : 'images.running')}</p>{/if}
        <ul class="space-y-1 text-sm" aria-live="polite">
          {#each hub.results as row (row.id)}<li class="wrap-anywhere"><strong>{row.name}</strong>: <span>{resultText(row)}</span></li>{/each}
        </ul>
      </div>
    {/if}
    {#if !canRead || hub.failure === 'denied'}
      <Alert tone="warning">{t('denied')}</Alert>
    {:else}
      {#if hub.failure}<Alert tone="danger">{t(hub.failure === 'scope' ? 'images.reason.scope' : 'images.loadFailed')}</Alert>{/if}
      {#if hub.loading}<LoadingState variant={hub.images ? 'inline' : 'section'} label={t('loading')} />{/if}
      {#if hub.images}
        {#if hub.truncated}<Alert tone="warning">{t('images.truncated', { count: hub.images.length })}</Alert>{/if}
        {#if !hub.images.length}
          <p class="text-sm text-ink-2">{t('images.empty')}</p>
        {:else}
          <TableControls {view} id="hub-published-images" bind:search />
          {#if !visible.length}<p class="text-sm text-ink-2">{commonText('table.noMatches')}</p>{/if}
          {#if deletable.length > 1}
            <div class="flex flex-wrap items-center gap-3">
              <SelectionCheckbox checked={chosen.length === deletable.length} indeterminate={chosen.length > 0 && chosen.length < deletable.length}
                disabled={locked} ariaLabel={t('images.selectAll')} onclick={toggleAll} />
              <span class="text-xs text-ink-2">{t('images.selectAll')}</span>
              <Button variant="danger-outline" size="sm" disabled={locked || !chosen.length} onclick={() => void remove(chosen)}>{t('images.deleteMany', { count: chosen.length })}</Button>
            </div>
          {/if}
          <ul class="divide-y divide-line">
            {#each visible as row (row.id)}
              {@const reason = hub.blocked(row)}
              <li class="flex flex-wrap items-start gap-3 py-3 min-w-0">
                {#if reason === null && deletable.length > 1}
                  <SelectionCheckbox checked={marked.has(row.id)} disabled={locked} ariaLabel={t('images.select', { name: row.name })} onclick={() => toggle(row.id)} />
                {/if}
                <div class="min-w-0 flex-1 basis-48 space-y-1">
                  <strong class="block text-sm wrap-anywhere">{row.name}</strong>
                  <p class="text-xs text-ink-2">{runText(`visibility.${row.visibility}`)} · {created(row.created_at)}</p>
                  <code class="block break-all text-xs">{row.id}</code>
                  {#if reason}<p class="text-xs text-ink-2">{t(`images.blocked.${reason}`)}</p>{/if}
                </div>
                {#if reason === null}
                  <Button variant="danger-outline" size="sm" ariaLabel={`${t('images.delete')} · ${row.name} · ${row.id}`} disabled={locked} onclick={() => void remove([row])}>{t('images.delete')}</Button>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      {/if}
    {/if}
  </section>
</Card>
