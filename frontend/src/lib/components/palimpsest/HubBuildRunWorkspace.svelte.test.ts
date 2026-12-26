import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/palimpsest-hub-run';
import { t as imageText } from '$lib/i18n/ns/palimpsest-hub';
import { HubRunError, type HubImageJob, type HubRunInstance } from '$lib/api/palimpsestHubRun';
import type * as HubRunModule from '$lib/api/palimpsestHubRun';
import { confirmDialog, dialogState } from '$lib/stores/confirm.svelte';
import HubBuildRunWorkspace from './HubBuildRunWorkspace.svelte';

const api = vi.hoisted(() => ({
  me: vi.fn(), jobs: vi.fn(), job: vi.fn(), build: vi.fn(), options: vi.fn(), instances: vi.fn(), instance: vi.fn(),
  run: vi.fn(), action: vi.fn(), connection: vi.fn(), renew: vi.fn(), deleteJob: vi.fn(),
}));
vi.mock('$lib/api/palimpsestHubRun', async (importOriginal) => ({
  ...await importOriginal<typeof HubRunModule>(), hubRunApi: () => api,
}));
const owner = { scope: 'scope', userId: 'user', projectId: 'project' };
const bottom = `sha256:${'a'.repeat(64)}`;
const top = `sha256:${'b'.repeat(64)}`;
const job: HubImageJob = {
  id: 'job-a', request_id: 'build-a', name: 'sample', status: 'complete', kind: 'registry', visibility: 'private',
  created_at: '2026-01-02', output_digests: [bottom, top],
};
const vm: HubRunInstance = {
  id: 'vm-a', request_id: 'run-a', name: 'sample-vm', lifecycle: 'dev', status: 'ready', provider_phase: 'server_attempted',
  server_create_attempted: true, server_id: 'nova', layer_digests: [bottom, top], writable_gib: 8,
  created_at: '2026-01-02', updated_at: '2026-01-02', result: { message: '<script>guest output</script>' },
};

beforeEach(() => {
  vi.resetAllMocks();
  // jsdom has no canvas renderer; exercise the loading component’s fallback.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  api.me.mockResolvedValue({ user_id: owner.userId, project_id: owner.projectId, capabilities: { inventory: true, build: true, upload: true } });
  api.jobs.mockResolvedValue([job]);
  api.job.mockResolvedValue(job);
  api.instances.mockResolvedValue([vm]);
  api.instance.mockResolvedValue(vm);
  api.options.mockResolvedValue({
    images: [{ id: 'base', name: 'Base', min_disk_gib: 12, size_bytes: 1, disk_format: 'raw' }],
    flavors: [{ id: 'flavor', name: 'Flavor', vcpus: 2, ram_mib: 1024 }], networks: [{ id: 'network', name: 'Network' }],
    key_names: ['key'], limits: { max_boot_gib: 64, max_writable_gib: 32 }, truncated: {},
  });
});
afterEach(() => { cleanup(); dialogState.reject(); vi.restoreAllMocks(); });

it('renders text receipts and grants lifecycle buttons by phase, authority and known ownership', async () => {
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  expect(await screen.findByRole('button', { name: `${t('action.stop')} · ${vm.name}` })).toBeTruthy();
  expect(screen.queryByRole('button', { name: `${t('action.resume')} · ${vm.name}` })).toBeNull();
  expect(screen.queryByRole('button', { name: `${t('action.renew')} · ${vm.name}` })).toBeNull();
  const output = screen.getByText(/guest output/);
  expect(output.textContent).toContain('<script>guest output</script>');
  expect(output.querySelector('script')).toBeNull();
});

it('closes its own confirmation when write authority is lost without dispatching an action', async () => {
  const mounted = render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  await fireEvent.click(await screen.findByRole('button', { name: `${t('action.delete')} · ${vm.name}` }));
  expect(dialogState.open).toBe(true);
  expect(dialogState.requiredText).toBe(vm.name);
  await mounted.rerender({ canWrite: false });
  expect(dialogState.open).toBe(false);
  expect(api.action).not.toHaveBeenCalled();
});

it('does not close a confirmation opened by another component while unmounting', async () => {
  const mounted = render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  await fireEvent.click(await screen.findByRole('button', { name: `${t('action.stop')} · ${vm.name}` }));
  const ownRequest = dialogState.requestId;
  void confirmDialog('A newer confirmation');
  const otherRequest = dialogState.requestId;
  expect(otherRequest).toBeGreaterThan(ownRequest);
  mounted.unmount();
  expect(dialogState.open).toBe(true);
  expect(dialogState.requestId).toBe(otherRequest);
  expect(api.action).not.toHaveBeenCalled();
});

it('unlocks after the hold and a fresh detail read without announcing a resolved outcome', async () => {
  const clock = vi.spyOn(Date, 'now');
  const now = Date.now();
  clock.mockReturnValue(now);
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  const stop = await screen.findByRole('button', { name: `${t('action.stop')} · ${vm.name}` }) as HTMLButtonElement;
  const remove = screen.getByRole('button', { name: `${t('action.delete')} · ${vm.name}` }) as HTMLButtonElement;
  const check = screen.getByRole('button', { name: `${t('checkProvider')} · ${vm.name}` });
  await waitFor(() => expect(api.instance).toHaveBeenCalledTimes(1));
  api.action.mockRejectedValueOnce(new HubRunError(503, now + 10_000, 'unknown provider outcome'));
  await fireEvent.click(stop);
  dialogState.accept();
  expect(await screen.findByText('unknown provider outcome')).toBeTruthy();
  expect(remove.disabled).toBe(true);
  await fireEvent.click(check);
  expect(api.instance).toHaveBeenCalledTimes(1);
  clock.mockReturnValue(now + 10_001);
  await fireEvent.click(check);
  await waitFor(() => expect(remove.disabled).toBe(false));
  expect(screen.getByText(t('unknown'))).toBeTruthy();
  expect(api.instance).toHaveBeenCalledTimes(2);
  expect(api.action).toHaveBeenCalledTimes(1);
});

it('uses internal and dev defaults and passes a completed job’s exact ordered layer digests', async () => {
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  const build = within(await screen.findByRole('form', { name: t('build') }));
  expect((build.getByRole('combobox', { name: t('visibility') }) as HTMLSelectElement).value).toBe('internal');
  const form = await screen.findByRole('form', { name: t('run') });
  const run = within(form);
  expect((run.getByRole('combobox', { name: t('lifecycle') }) as HTMLSelectElement).value).toBe('dev');
  await fireEvent.change(run.getByRole('combobox', { name: t('jobSource') }), { target: { value: job.id } });
  await fireEvent.input(run.getByRole('textbox', { name: t('name') }), { target: { value: 'new-vm' } });
  await fireEvent.change(run.getByRole('combobox', { name: t('bootImage') }), { target: { value: 'base' } });
  await fireEvent.change(run.getByRole('combobox', { name: t('flavor') }), { target: { value: 'flavor' } });
  await fireEvent.change(run.getByRole('combobox', { name: t('network') }), { target: { value: 'network' } });
  expect((run.getByRole('spinbutton', { name: t('bootGiB') }) as HTMLInputElement).value).toBe('12');
  expect((run.getByRole('spinbutton', { name: t('writableGiB') }) as HTMLInputElement).value).toBe('8');
  api.run.mockImplementation(async (_body, request_id) => ({ ...vm, request_id, id: 'new-vm-id', name: 'new-vm' }));
  await fireEvent.submit(form);
  expect(api.run).toHaveBeenCalledExactlyOnceWith({
    name: 'new-vm', lifecycle: 'dev', image_job_id: job.id, layer_digests: [bottom, top],
    image_id: 'base', flavor_id: 'flavor', network_id: 'network', boot_gib: 12, writable_gib: 8,
  }, expect.stringMatching(/^[0-9a-f-]{36}$/));
  expect(await screen.findByRole('button', { name: `${t('action.renew')} · new-vm` })).toBeTruthy();
});

it('reconciles an uncertain admission via GET and only retries unchanged bytes on explicit submit', async () => {
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  const form = await screen.findByRole('form', { name: t('build') });
  const build = within(form);
  await fireEvent.input(build.getByRole('textbox', { name: t('name') }), { target: { value: 'example' } });
  await fireEvent.input(build.getByRole('textbox', { name: t('osFamily') }), { target: { value: 'alpine' } });
  await fireEvent.input(build.getByRole('textbox', { name: t('osVersion') }), { target: { value: '3' } });
  await fireEvent.input(build.getByRole('textbox', { name: t('reference') }), { target: { value: 'alpine:3' } });
  await waitFor(() => expect(api.jobs).toHaveBeenCalledTimes(1));
  api.build.mockRejectedValueOnce(new HubRunError(502, 0, 'unconfirmed'));
  await fireEvent.submit(form);
  expect(await screen.findByText(t('unknown'))).toBeTruthy();
  await waitFor(() => expect(api.jobs.mock.calls.length).toBeGreaterThan(1));
  expect(api.build).toHaveBeenCalledTimes(1);
  api.build.mockImplementationOnce(async (_body, request_id) => ({ ...job, request_id, id: 'job-b' }));
  await fireEvent.submit(form);
  await waitFor(() => expect(api.build).toHaveBeenCalledTimes(2));
  expect(api.build.mock.calls[1]).toEqual(api.build.mock.calls[0]);
});

it('deletes only a confirmed finished job and keeps it after a definite refusal', async () => {
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  const remove = await screen.findByRole('button', { name: `${t('action.delete')} · ${job.name} · ${job.id}` });
  await fireEvent.click(remove);
  expect(dialogState.requiredText).toBe(job.id);
  dialogState.reject();
  await waitFor(() => expect(dialogState.open).toBe(false));
  expect(api.deleteJob).not.toHaveBeenCalled();
  api.deleteJob.mockRejectedValueOnce(new HubRunError(409, 0, 'refused', 'IMAGE_IN_USE'));
  await fireEvent.click(remove);
  dialogState.accept(job.id);
  expect(await screen.findByText(imageText('images.reason.inUse'))).toBeTruthy();
  expect(screen.getByText(job.id)).toBeTruthy();
  api.deleteJob.mockResolvedValueOnce(undefined);
  await fireEvent.click(remove);
  dialogState.accept(job.id);
  await waitFor(() => expect(screen.queryByText(job.id)).toBeNull());
  expect(api.deleteJob).toHaveBeenNthCalledWith(2, job.id);
});

it('keeps a readable job after 404 and forgets only a job that is really gone', async () => {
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

it('does not offer deletion for a running job', async () => {
  api.jobs.mockResolvedValue([{ ...job, status: 'building' }]);
  render(HubBuildRunWorkspace, { owner, active: true, canRead: true, canWrite: true });
  expect(await screen.findByText(job.id)).toBeTruthy();
  expect(screen.queryByRole('button', { name: `${t('action.delete')} · ${job.name} · ${job.id}` })).toBeNull();
});
