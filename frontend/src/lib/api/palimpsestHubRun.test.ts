import { beforeEach, expect, it, vi } from 'vitest';
import { get, type Writable } from 'svelte/store';
import { auth, type AuthState } from '$lib/stores/auth';
import { currentHubRunOwner, hubRunApi, type HubRunInstance } from './palimpsestHubRun';

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock('$lib/api/client', () => ({ fetchWithAuth }));
// The factory is hoisted before imports; resolve Svelte’s store constructor inside the mock.
vi.mock('$lib/stores/auth', async () => {
  const { writable } = await import('svelte/store');
  return { auth: writable({}), authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false) };
});
const actor = auth as Writable<AuthState>;
const scope = { token: 'browser-token', userId: 'user-a', projectId: 'project-a', sessionId: 'session-a' };
const declarations = { name: 'example', os_family: 'ubuntu', os_version: '24.04', visibility: 'private' } as const;
const instance: HubRunInstance = {
  id: 'vm', request_id: 'request', name: 'vm', lifecycle: 'dev', status: 'booting', provider_phase: 'volume_ready',
  boot_volume_id: 'volume', server_create_attempted: false, layer_digests: [], writable_gib: 8, created_at: '', updated_at: '',
};

beforeEach(() => {
  actor.set(scope as AuthState);
  fetchWithAuth.mockReset();
  fetchWithAuth.mockImplementation(async () => Response.json({ ok: true }));
});

it('sends the explicit Hub paths, verbs and immutable request bodies without write replay', async () => {
  const api = hubRunApi(currentHubRunOwner()!, new AbortController().signal);
  const registry = { ...declarations, reference: 'library/alpine:3' };
  const dockerfile = { ...declarations, dockerfile: 'FROM alpine\n', target: 'build', build_args: { EXAMPLE: 'value' } };
  const git = { ...declarations, repo_url: 'https://example.org/repo', revision: 'a'.repeat(40), dockerfile_path: 'Dockerfile', context_subdir: '.' };
  const vm = { name: 'vm', lifecycle: 'dev', image_job_id: 'job', layer_digests: ['digest-2', 'digest-1'], image_id: 'base', flavor_id: 'flavor', network_id: 'network', boot_gib: 9, writable_gib: 8 } as const;
  await api.me(); await api.jobs(); await api.job('job'); await api.options(); await api.instances(); await api.instance('vm'); await api.connection('vm');
  await api.build({ kind: 'registry', body: registry }, 'build-registry');
  await api.build({ kind: 'dockerfile', body: dockerfile }, 'build-dockerfile');
  await api.build({ kind: 'git', body: git }, 'build-git');
  await api.run({ ...vm, layer_digests: [...vm.layer_digests] }, 'request');
  await api.action(instance, 'start'); await api.action(instance, 'removeVolume');
  await api.action(instance, 'stop'); await api.action(instance, 'resume'); await api.renew('vm'); await api.action(instance, 'delete');
  fetchWithAuth.mockResolvedValueOnce(new Response(null, { status: 204 }));
  await expect(api.deleteJob('job')).resolves.toBeUndefined();

  expect(fetchWithAuth.mock.calls.map(([path, init, token, project, options]) => {
    expect(path).toMatch(/^\/api\/v1\/palimpsest\/hub\//);
    expect([token, project]).toEqual(['browser-token', 'project-a']);
    expect(options.replayOnUnauthorized).toBe(init.method === 'GET');
    return [init.method, path.slice('/api/v1/palimpsest/hub'.length), init.body && JSON.parse(init.body)];
  })).toEqual([
    ['GET', '/me', undefined], ['GET', '/image-jobs?limit=100', undefined], ['GET', '/image-jobs/job', undefined],
    ['GET', '/instance-options', undefined], ['GET', '/instances?limit=100', undefined], ['GET', '/instances/vm', undefined],
    ['GET', '/instances/vm/connection', undefined], ['POST', '/registry-imports', { ...registry, request_id: 'build-registry' }],
    ['POST', '/dockerfile-builds', { ...dockerfile, request_id: 'build-dockerfile' }], ['POST', '/git-builds', { ...git, request_id: 'build-git' }],
    ['POST', '/instances', { ...vm, request_id: 'request' }],
    ['POST', '/instances/vm/advance', { operation: 'create-server', request_id: 'request', boot_volume_id: 'volume' }],
    ['POST', '/instances/vm/advance', { operation: 'delete-volume', request_id: 'request', boot_volume_id: 'volume' }],
    ['POST', '/instances/vm/stop', undefined], ['POST', '/instances/vm/resume', undefined], ['POST', '/instances/vm/lifecycle/renew', undefined],
    ['DELETE', '/instances/vm', undefined], ['DELETE', '/image-jobs/job', undefined],
  ]);
});

it('keeps Retry-After and structured refusal text without redispatch', async () => {
  vi.spyOn(Date, 'now').mockReturnValueOnce(2_000);
  fetchWithAuth.mockResolvedValueOnce(Response.json({ detail: [{ msg: 'hold' }] }, { status: 503, headers: { 'Retry-After': '1' } }));
  const api = hubRunApi(currentHubRunOwner()!, new AbortController().signal);
  await expect(api.action(instance, 'stop')).rejects.toMatchObject({ status: 503, retryAt: 3_000, message: '[{"msg":"hold"}]' });
  expect(fetchWithAuth).toHaveBeenCalledTimes(1);
  vi.restoreAllMocks();
});

it('retains same-session token rotation but discards a response across owner ABA', async () => {
  const api = hubRunApi(currentHubRunOwner()!, new AbortController().signal);
  const pending = Promise.withResolvers<Response>();
  fetchWithAuth.mockReturnValueOnce(pending.promise);
  const read = api.instances();
  actor.update(state => ({ ...state, token: 'rotated' }));
  pending.resolve(Response.json([]));
  await expect(read).resolves.toEqual([]);

  const second = Promise.withResolvers<Response>();
  fetchWithAuth.mockReturnValueOnce(second.promise);
  const stale = api.instances();
  const owner = get(actor);
  actor.set({ ...owner, sessionId: 'session-b' });
  actor.set(owner);
  second.resolve(Response.json([instance]));
  await expect(stale).rejects.toMatchObject({ name: 'AbortError' });
});
