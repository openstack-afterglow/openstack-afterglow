import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/palimpsest-hub';
import { HubRunError, imageDeleteReason, type HubPublishedImage } from '$lib/api/palimpsestHubRun';
import type * as HubRunModule from '$lib/api/palimpsestHubRun';
import { dialogState } from '$lib/stores/confirm.svelte';
import HubPublishedImages from './HubPublishedImages.svelte';

const api = vi.hoisted(() => ({ me: vi.fn(), jobs: vi.fn(), publishedImages: vi.fn(), deletePublishedImage: vi.fn() }));
vi.mock('$lib/api/palimpsestHubRun', async (importOriginal) => ({
  ...await importOriginal<typeof HubRunModule>(), hubRunApi: () => api,
}));
const owner = { scope: 'scope', userId: 'user', projectId: 'project' };
const row = (id: string, extra: Partial<HubPublishedImage> = {}): HubPublishedImage =>
  ({ id, name: `name-${id}`, project_id: 'project', created_by: 'user', visibility: 'private', created_at: '2026-01-02T00:00:00', ...extra });
const mine = row('mine');
const rows = [mine, row('foreign', { created_by: null }), row('elsewhere', { project_id: 'other' }), row('built')];
const list = (images: HubPublishedImage[]) => ({ images, truncated: false });
const deleteName = (image: HubPublishedImage) => `${t('images.delete')} · ${image.name} · ${image.id}`;

beforeEach(() => {
  vi.resetAllMocks();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  api.me.mockResolvedValue({ user_id: 'user', project_id: 'project', capabilities: { inventory: true, upload: true } });
  api.jobs.mockResolvedValue([{ id: 'job', published_image_id: 'built' }]);
  api.publishedImages.mockResolvedValue(list(rows));
  api.deletePublishedImage.mockResolvedValue(undefined);
});
afterEach(() => { cleanup(); dialogState.reject(); vi.restoreAllMocks(); });

const open = async () => {
  render(HubPublishedImages, { owner, canRead: true, canWrite: true });
  return screen.findByRole('button', { name: deleteName(mine) });
};

it('offers deletion only for the caller’s own direct publication', async () => {
  await open();
  for (const image of rows.slice(1)) expect(screen.queryByRole('button', { name: deleteName(image) })).toBeNull();
  expect(screen.getAllByText(t('images.blocked.notYours'))).toHaveLength(2);
  expect(screen.getByText(t('images.blocked.hasJob'))).toBeTruthy();
});

it('offers no deletion without write permission', async () => {
  render(HubPublishedImages, { owner, canRead: true, canWrite: false });
  expect(await screen.findByText(t('images.blocked.readOnly'))).toBeTruthy();
  expect(screen.queryByRole('button', { name: deleteName(mine) })).toBeNull();
});

it('confirms by name, deletes once and updates the list', async () => {
  const remove = await open();
  await fireEvent.click(remove);
  expect(dialogState.message).toBe(t('images.confirm', { name: mine.name }));
  expect(dialogState.requiredText).toBe(mine.name);
  api.publishedImages.mockResolvedValue(list(rows.slice(1)));
  dialogState.accept(mine.name);
  expect(await screen.findByText(t('images.state.deleted'))).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole('button', { name: deleteName(mine) })).toBeNull());
  expect(api.deletePublishedImage).toHaveBeenCalledTimes(1);
  expect(api.deletePublishedImage).toHaveBeenCalledWith('mine');
  expect(screen.getByRole('group', { name: t('images.results') })).toBeTruthy();
});

it('sends nothing when the confirmation is cancelled', async () => {
  await fireEvent.click(await open());
  dialogState.reject();
  await waitFor(() => expect((screen.getByRole('button', { name: deleteName(mine) }) as HTMLButtonElement).disabled).toBe(false));
  expect(api.deletePublishedImage).not.toHaveBeenCalled();
});

it.each([
  [409, 'IMAGE_IN_USE', 'inUse'], [403, 'ACTION_DENIED', 'denied'], [404, 'IMAGE_NOT_FOUND', 'notFound'], [503, 'RESULT_UNKNOWN', 'unknown'],
] as const)('keeps the image and shows the reason of a %i refusal', async (status, code, reason) => {
  api.deletePublishedImage.mockRejectedValue(new HubRunError(status, 0, 'refused', code));
  await fireEvent.click(await open());
  dialogState.accept(mine.name);
  expect(await screen.findByText(t(`images.reason.${reason}`))).toBeTruthy();
  expect(await screen.findByRole('button', { name: deleteName(mine) })).toBeTruthy();
  expect(api.deletePublishedImage).toHaveBeenCalledTimes(1);
});

it('deletes the chosen images one by one and stops after a lost answer', async () => {
  const others = [row('a'), row('b')];
  api.publishedImages.mockResolvedValue(list(others));
  api.deletePublishedImage.mockRejectedValue(new HubRunError(503, 0, 'refused', 'RESULT_UNKNOWN'));
  render(HubPublishedImages, { owner, canRead: true, canWrite: true });
  await fireEvent.click(await screen.findByRole('checkbox', { name: t('images.selectAll') }));
  await fireEvent.click(screen.getByRole('button', { name: t('images.deleteMany', { count: 2 }) }));
  expect(dialogState.message).toContain('name-a');
  expect(dialogState.message).toContain('name-b');
  dialogState.accept('2');
  expect(await screen.findByText(t('images.state.listed'), undefined, { timeout: 4000 }).catch(() => screen.findByText(t('images.state.skipped')))).toBeTruthy();
  expect(await screen.findByText(t('images.state.skipped'))).toBeTruthy();
  expect(api.deletePublishedImage).toHaveBeenCalledTimes(1);
});

it('maps only known refusals and treats everything uncertain as unknown', () => {
  expect(imageDeleteReason(new Error('network'))).toBe('unknown');
  expect(imageDeleteReason(new HubRunError(500, 0, 'x'))).toBe('unknown');
  expect(imageDeleteReason(new HubRunError(409, 0, 'x', 'IMAGE_MANAGED'))).toBe('managed');
  expect(imageDeleteReason(new HubRunError(409, 0, 'x', 'toString'))).toBe('conflict');
  expect(imageDeleteReason(new HubRunError(429, 0, 'x'))).toBe('rateLimited');
});
