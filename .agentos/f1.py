import re,glob
d=glob.glob('frontend/src/lib/*/palimpsest')[0]
p='frontend/src/lib/api/palimpsestHubRun.ts'; s=open(p).read()
def r(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
r('''export interface HubInstanceOptions {''','''/** Publications the caller can see, including those of other users and projects. */
export interface HubPublishedImage {
  id: string;
  name: string;
  project_id: string;
  visibility: HubVisibility;
  created_at: string;
  /** The Hub sends the creator only when it is the caller. */
  created_by?: string | null;
  migration?: unknown;
  composition?: unknown;
}
export interface HubInstanceOptions {''')
r('constructor(readonly status: number, readonly retryAt: number, message: string) { super(message); }','constructor(readonly status: number, readonly retryAt: number, message: string, readonly code = \'\') { super(message); }')
r('''function retryDeadline(''','''const refusals = {
  IMAGE_IN_USE: 'inUse', IMAGE_HAS_JOB: 'hasJob', IMAGE_MANAGED: 'managed', IMAGE_REFERENCED: 'referenced',
  IMAGE_JOB_RUNNING: 'jobRunning', PROJECT_SCOPE_MISMATCH: 'scope',
} as const;
export type ImageDeleteReason = (typeof refusals)[keyof typeof refusals]
  | 'conflict' | 'notFound' | 'rateLimited' | 'denied' | 'signedOut' | 'rejected' | 'unknown';
/** Why a deletion did not succeed. `unknown` means it may still have happened. */
export function imageDeleteReason(error: unknown): ImageDeleteReason {
  if (!(error instanceof HubRunError) || error.status >= 500 || error.status === 408) return 'unknown';
  if (Object.hasOwn(refusals, error.code)) return refusals[error.code as keyof typeof refusals];
  switch (error.status) {
    case 401: return 'signedOut';
    case 403: return 'denied';
    case 404: return 'notFound';
    case 409: return 'conflict';
    case 429: return 'rateLimited';
    default: return 'rejected';
  }
}

function retryDeadline(''')
r('''(typeof detail === 'string' ? detail : JSON.stringify(detail)) || String(response.status));''','''(typeof detail === 'string' ? detail : JSON.stringify(detail)) || String(response.status),
        typeof envelope?.error?.code === 'string' ? envelope.error.code : '');''')
r('''export function hubRunApi(''','''export const PUBLISHED_IMAGE_PAGE = 200;
const publishedImagePages = 5;
/** The Hub lists oldest first and has no owner filter, so read a bounded number of pages. */
async function publishedImages(read: <T>(path: string) => Promise<T>): Promise<{ images: HubPublishedImage[]; truncated: boolean }> {
  const images = new Map<string, HubPublishedImage>();
  for (let page = 0; page < publishedImagePages; page++) {
    const items = (await read<{ items?: HubPublishedImage[] } | null>(
      `/published-images?limit=${PUBLISHED_IMAGE_PAGE}&offset=${page * PUBLISHED_IMAGE_PAGE}`))?.items;
    if (!Array.isArray(items) || items.length > PUBLISHED_IMAGE_PAGE
      || !items.every(row => (['id', 'name', 'project_id', 'visibility', 'created_at'] as const).every(key => typeof row?.[key] === 'string'))) {
      throw new Error('Unexpected published image list');
    }
    for (const row of items) images.set(row.id, row);
    if (items.length < PUBLISHED_IMAGE_PAGE) return { images: [...images.values()], truncated: false };
  }
  return { images: [...images.values()], truncated: true };
}

export function hubRunApi(''')
r('''    build: (intent: HubBuildIntent, request_id''','''    publishedImages: () => publishedImages(read),
    deletePublishedImage: (id: string) => request<void>(owner, signal, `/published-images/${encodeURIComponent(id)}`, 'DELETE'),
    build: (intent: HubBuildIntent, request_id''')
open(p,'w').write(s)

p=d+'/hubRunController.svelte.ts'; s=open(p).read()
r("import { hubRunApi, HubRunError,","import { hubRunApi, HubRunError, imageDeleteReason, type ImageDeleteReason,")
r("detail?: string; id?: string };","detail?: string; id?: string; reason?: ImageDeleteReason };")
a=s.index("      // A retry after an unknown outcome finds the job already gone."); b=s.index("    } finally {",a)
s=s[:a]+'''      // 404 also covers a job of another user, so only an unreadable job counts as gone.
      const missing = error instanceof HubRunError && error.status === 404;
      const gone = missing && await api.job(id).then(() => false,
        (failure: unknown) => failure instanceof HubRunError && failure.status === 404);
      if (!current()) return;
      if (gone) forgetJob(id);
      else {
        const reason = imageDeleteReason(error);
        notices = { ...notices, [key]: { result: reason === 'unknown' ? 'unknown' : 'error', reason } };
        hold(key, error);
      }
'''+s[b:]
open(p,'w').write(s)

p=d+'/HubBuildRunWorkspace.svelte'; s=open(p).read()
r("  import { t as common } from","  import { t as imageText } from '$lib/i18n/ns/palimpsest-hub';\n  import { t as common } from")
r("      {#if notice.detail}","      {#if notice.reason && notice.reason !== 'unknown'}<p class=\"text-ink-2\">{imageText(`images.reason.${notice.reason}`)}</p>{/if}\n      {#if notice.detail}")
open(p,'w').write(s)

p=d+'/HubBuildRunWorkspace.svelte.test.ts'; s=open(p).read()
r("import { t } from '$lib/i18n/ns/palimpsest-hub-run';","import { t } from '$lib/i18n/ns/palimpsest-hub-run';\nimport { t as imageText } from '$lib/i18n/ns/palimpsest-hub';")
r("new HubRunError(409, 0, 'image job is used by an instance')","new HubRunError(409, 0, 'refused', 'IMAGE_IN_USE')")
r("screen.findByText('image job is used by an instance')","screen.findByText(imageText('images.reason.inUse'))")
r("it('does not offer deletion for a running job'","""it('keeps a readable job after 404 and forgets only a job that is really gone', async () => {
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  const remove = await screen.findByRole('button', { name: `${t('action.delete')} · ${job.name} · ${job.id}` });
  api.deleteJob.mockRejectedValue(new HubRunError(404, 0, 'refused', 'IMAGE_NOT_FOUND'));
  await fireEvent.click(remove);
  dialogState.accept(job.id);
  expect(await screen.findByText(imageText('images.reason.notFound'))).toBeTruthy();
  expect(screen.getByText(job.id)).toBeTruthy();
  api.job.mockRejectedValue(new HubRunError(404, 0, 'image job not found'));
  await waitFor(() => expect((remove as HTMLButtonElement).disabled).toBe(false));
  await fireEvent.click(remove);
  dialogState.accept(job.id);
  await waitFor(() => expect(screen.queryByText(job.id)).toBeNull());
});

it('does not offer deletion for a running job'""")
open(p,'w').write(s)

p=d+'/HubArtifactsPanel.svelte'; s=open(p).read()
r("      <h3 class=\"text-sm font-semibold\">{t('inventory')}</h3>\n","      <h3 class=\"text-sm font-semibold\">{t('inventory')}</h3>\n      <p class=\"text-xs text-ink-2\">{t('layers.noDelete')}</p>\n")
open(p,'w').write(s)
p='frontend/src/routes/palimpsest/packages/+page.svelte'; s=open(p).read()
s,n=re.subn(r"(  import HubArtifactsPanel from '([^']+)HubArtifactsPanel.svelte';\n)",r"\1  import HubPublishedImagesPanel from '\2HubPublishedImagesPanel.svelte';\n",s); assert n==1
s,n=re.subn(r"(        )(<HubArtifactsPanel identity=)",r"\1<HubPublishedImagesPanel />\n\1\2",s); assert n==1
r('aria-labelledby="palimpsest-workspace-tabs-hub" tabindex="0">','aria-labelledby="palimpsest-workspace-tabs-hub" tabindex="0" class="space-y-4">')
open(p,'w').write(s)
