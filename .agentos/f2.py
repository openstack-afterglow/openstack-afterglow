import glob
d=glob.glob('frontend/src/lib/*/palimpsest')[0]
ui=d.replace('frontend/src/lib/','$lib/').replace('/palimpsest','/ui')
open(d+'/publishedImagesController.svelte.ts','w').write('''import { hubRunApi, HubRunError, imageDeleteReason, type HubPublishedImage, type HubRunOwner, type ImageDeleteReason } from '$lib/api/palimpsestHubRun';
import type { HubMe } from '$lib/api/palimpsestHub';

/** The Hub allows 30 deletions a minute, so a batch starts one every two seconds or slower. */
export const DELETE_SPACING_MS = 2_100;
const defaultRetryMs = 60_000;
const maxRetryMs = 120_000;
const rateLimitRetries = 2;

export type ImageBlock = 'notYours' | 'managed' | 'hasJob' | 'readOnly';
export type ImageResult = { id: string; name: string } & (
  | { state: 'waiting' | 'deleting' | 'deleted' | 'skipped' | 'absent' | 'listed' }
  | { state: 'refused' | 'unknown'; reason: ImageDeleteReason });

export function createPublishedImagesController(owner: HubRunOwner, canRead: () => boolean, canWrite: () => boolean) {
  const abort = new AbortController();
  const api = hubRunApi(owner, abort.signal);
  const deleted = new Set<string>();
  let me = $state.raw<HubMe | null>(null);
  let images = $state.raw<HubPublishedImage[] | null>(null);
  let jobImages = $state.raw<ReadonlySet<string>>(new Set());
  let truncated = $state(false);
  let loading = $state(false);
  let running = $state(false);
  let rateLimited = $state(false);
  let failure = $state.raw<'load' | 'denied' | 'scope' | null>(null);
  let results = $state.raw<ImageResult[]>([]);
  let sequence = 0;
  let stopping = false;
  let wake: (() => void) | undefined;
  const alive = () => !abort.signal.aborted;
  const writable = () => canRead() && canWrite() && !!me?.capabilities.upload;

  /** Why the row has no delete action, from what the Hub reports. The Hub decides again on deletion. */
  function blocked(row: HubPublishedImage): ImageBlock | null {
    if (!me || row.created_by !== me.user_id || row.project_id !== me.project_id) return 'notYours';
    if (row.migration || row.composition) return 'managed';
    if (jobImages.has(row.id)) return 'hasJob';
    return writable() ? null : 'readOnly';
  }

  async function load(): Promise<void> {
    if (!alive() || !canRead() || running) return;
    const request = ++sequence;
    const current = () => alive() && canRead() && request === sequence;
    loading = true;
    try {
      const actor = await api.me();
      if (!current()) return;
      if (actor.user_id !== owner.userId || actor.project_id !== owner.projectId) throw new Error('Hub identity mismatch');
      if (!actor.capabilities.inventory) {
        me = actor; images = null; failure = 'denied';
        return;
      }
      const [list, jobs] = await Promise.all([
        api.publishedImages(),
        // Without the job list the Hub still refuses such an image and says why.
        api.jobs().catch(() => null),
      ]);
      if (!current()) return;
      me = actor;
      images = list.images.filter(row => !deleted.has(row.id)).sort((a, b) => b.created_at.localeCompare(a.created_at));
      truncated = list.truncated;
      if (Array.isArray(jobs)) jobImages = new Set(jobs.flatMap(job => job.published_image_id ? [job.published_image_id] : []));
      failure = null;
      // This read started after the lost answer, so it can tell whether the image is still there.
      const listed = new Set(list.images.map(row => row.id));
      results = results.map((row): ImageResult => {
        if (row.state !== 'unknown' && row.state !== 'listed') return row;
        if (listed.has(row.id)) return { id: row.id, name: row.name, state: 'listed' };
        return list.truncated ? row : { id: row.id, name: row.name, state: 'absent' };
      });
    } catch (error) {
      if (!current()) return;
      failure = !(error instanceof HubRunError) ? 'load'
        : error.code === 'PROJECT_SCOPE_MISMATCH' ? 'scope' : error.status === 403 ? 'denied' : 'load';
      if (failure !== 'load') images = null;
    } finally {
      if (request === sequence) loading = false;
    }
  }

  function pause(ms: number): Promise<void> {
    return new Promise(resolve => {
      const done = () => { clearTimeout(timer); wake = undefined; resolve(); };
      const timer = setTimeout(done, ms);
      wake = done;
    });
  }

  async function remove(ids: string[]): Promise<void> {
    if (running || !alive()) return;
    const queue = (images ?? []).filter(row => ids.includes(row.id) && blocked(row) === null);
    if (!queue.length) return;
    ++sequence; // A list read that began before the deletion must not decide its outcome.
    loading = false;
    running = true; stopping = false;
    results = queue.map(({ id, name }) => ({ id, name, state: 'waiting' }));
    const set = (row: ImageResult) => { results = results.map(old => old.id === row.id ? row : old); };
    const proceed = () => alive() && !stopping && writable();
    let halted = false;
    for (const [index, { id, name }] of queue.entries()) {
      if (index && !halted && proceed()) await pause(DELETE_SPACING_MS);
      for (let attempt = 0; ; attempt++) {
        if (!alive()) return;
        if (halted || !proceed()) { set({ id, name, state: 'skipped' }); break; }
        set({ id, name, state: 'deleting' });
        try {
          await api.deletePublishedImage(id);
          if (!alive()) return;
          deleted.add(id);
          images = images?.filter(row => row.id !== id) ?? null;
          set({ id, name, state: 'deleted' });
          break;
        } catch (error) {
          if (!alive()) return;
          const reason = imageDeleteReason(error);
          if (reason === 'rateLimited' && attempt < rateLimitRetries) {
            // 429 is refused before any change, so the same image can be sent again after the wait.
            const wait = Math.max(((error as HubRunError).retryAt || Date.now() + defaultRetryMs) - Date.now(), 1_000);
            if (wait <= maxRetryMs) {
              set({ id, name, state: 'waiting' });
              rateLimited = true;
              await pause(wait);
              rateLimited = false;
              continue;
            }
          }
          set({ id, name, state: reason === 'unknown' ? 'unknown' : 'refused', reason });
          // Never continue blindly after a lost answer, a lost right or a persistent limit.
          halted = ['unknown', 'rateLimited', 'denied', 'signedOut', 'scope'].includes(reason);
          break;
        }
      }
    }
    running = false;
    await load();
  }

  return {
    get images() { return images; }, get truncated() { return truncated; }, get loading() { return loading; },
    get running() { return running; }, get rateLimited() { return rateLimited; }, get failure() { return failure; }, get results() { return results; },
    blocked, load, remove,
    /** Lets the request in flight finish and leaves the rest undeleted. */
    stop() { stopping = true; wake?.(); },
    dispose() { abort.abort(); wake?.(); },
  };
}
''')
open(d+'/HubPublishedImagesPanel.svelte','w').write('''<script lang="ts">
  import { onMount } from 'svelte';
  import { derived } from 'svelte/store';
  import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
  import { projectPermissions, serviceCapabilities } from '$lib/stores/servicePermissions';
  import { currentHubRunOwner, type HubRunOwner } from '$lib/api/palimpsestHubRun';
  import HubPublishedImages from './HubPublishedImages.svelte';

  let owner = $state.raw<HubRunOwner | null>(null);
  const ready = $derived(!!$projectPermissions.permissions && !$projectPermissions.loading && !$projectPermissions.error);
  const canRead = $derived(ready && $serviceCapabilities('palimpsest-inventory_reader'));
  const canWrite = $derived(canRead && $serviceCapabilities('palimpsest-publish_editor'));

  onMount(() => derived([auth, authReady, projectSwitching, logoutInProgress], currentHubRunOwner).subscribe(next => {
    // A token refresh keeps the owner, so a running deletion queue survives it.
    if (owner?.scope !== next?.scope) owner = next;
  }));
</script>

{#if owner && ready}
  {#key owner}<HubPublishedImages {owner} {canRead} {canWrite} />{/key}
{/if}
''')
open(d+'/HubPublishedImages.svelte','w').write('''<script lang="ts">
  import { onDestroy, tick, untrack } from 'svelte';
  import { t } from '$lib/i18n/ns/palimpsest-hub';
  import { t as runText } from '$lib/i18n/ns/palimpsest-hub-run';
  import { t as commonText } from '$lib/i18n/ns/common';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import type { HubPublishedImage, HubRunOwner } from '$lib/api/palimpsestHubRun';
  import { confirmDialog, dialogState } from '$lib/stores/confirm.svelte';
  import Alert from 'UI/Alert.svelte';
  import Button from 'UI/Button.svelte';
  import Card from 'UI/Card.svelte';
  import LoadingState from 'UI/LoadingState.svelte';
  import SelectionCheckbox from 'UI/SelectionCheckbox.svelte';
  import TableControls from 'UI/TableControls.svelte';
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
    const instant = Date.parse(/(?:Z|[+-]\\\\d{2}:\\\\d{2})$/.test(value) ? value : `${value}Z`);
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
      : `${t('images.confirmMany', { count: rows.length })}\\\\n\\\\n${names.join('\\\\n')}`, {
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
'''.replace("'UI/","'"+ui+"/").replace('\\\\','\\'))
