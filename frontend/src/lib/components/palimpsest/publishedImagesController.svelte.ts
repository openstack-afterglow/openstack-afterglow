import { hubRunApi, HubRunError, imageDeleteReason, type HubPublishedImage, type HubRunOwner, type ImageDeleteReason } from '$lib/api/palimpsestHubRun';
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
