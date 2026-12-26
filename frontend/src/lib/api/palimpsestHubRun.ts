import { get } from 'svelte/store';
import { fetchWithAuth } from '$lib/api/client';
import { publishMutation } from '$lib/operations/events';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { sessionScopeKey } from '$lib/utils/authSession';
import type { HubMe } from './palimpsestHub';

export interface HubRunOwner { scope: string; userId: string; projectId: string }
export type HubBuildKind = 'registry' | 'dockerfile' | 'git';
export type HubVisibility = 'private' | 'internal' | 'public';
export interface BuildDeclarations { name: string; os_family: string; os_version: string; visibility: HubVisibility }
export type HubBuildIntent =
  | { kind: 'registry'; body: BuildDeclarations & { reference: string } }
  | { kind: 'dockerfile'; body: BuildDeclarations & { dockerfile: string; target?: string; context_digest?: string; build_args?: Record<string, string> } }
  | { kind: 'git'; body: BuildDeclarations & { repo_url: string; revision: string; dockerfile_path: string; context_subdir: string } };
export interface HubImageJob {
  id: string;
  request_id: string;
  name: string;
  status: string;
  kind: string;
  visibility: HubVisibility;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  output_digests?: string[] | null;
  published_image_id?: string | null;
  error_code?: string | null;
  git?: unknown;
  result?: unknown;
  devcontainer?: unknown;
}
export interface HubInstanceOptions {
  images: { id: string; name: string; min_disk_gib: number; size_bytes: number; disk_format: string }[];
  flavors: { id: string; name: string; vcpus: number; ram_mib: number }[];
  networks: { id: string; name: string }[];
  key_names: string[];
  limits: { max_boot_gib: number; max_writable_gib: number };
  truncated: Record<string, boolean>;
}
export interface HubRunIntent {
  name: string;
  lifecycle: 'dev' | 'service';
  image_job_id?: string;
  layer_digests: string[];
  image_id: string;
  flavor_id: string;
  network_id: string;
  key_name?: string;
  boot_gib: number;
  writable_gib: number;
}
export interface HubRunInstance {
  id: string;
  request_id: string;
  name: string;
  lifecycle: 'dev' | 'service';
  status: string;
  provider_phase: string;
  provider_status?: string | null;
  server_create_attempted: boolean;
  boot_volume_id?: string | null;
  server_id?: string | null;
  image_job_id?: string | null;
  layer_digests: string[];
  writable_gib: number;
  key_name?: string | null;
  error_code?: string | null;
  result?: unknown;
  result_recorded_at?: string | null;
  resume_result?: unknown;
  restart?: unknown;
  created_at: string;
  updated_at: string;
}
export type HubRunAction = 'start' | 'removeVolume' | 'stop' | 'resume' | 'renew' | 'delete';
export type HubRenewal = { instance_id: string; trust_expires_at: string };
const root = '/api/v1/palimpsest/hub';
const buildPaths = { registry: '/registry-imports', dockerfile: '/dockerfile-builds', git: '/git-builds' } as const;
const instancePath = (id: string) => `/instances/${encodeURIComponent(id)}`;

export class HubRunError extends Error {
  constructor(readonly status: number, readonly retryAt: number, message: string) { super(message); }
}

function retryDeadline(header: string | null): number {
  if (!header) return 0;
  const value = header.trim();
  const deadline = /^\d+$/.test(value) ? Date.now() + Number(value) * 1000 : Date.parse(value);
  return Number.isFinite(deadline) ? deadline : 0;
}

export function currentHubRunOwner(): HubRunOwner | null {
  const state = get(auth);
  return state.token && state.userId && state.projectId && get(authReady) && !get(projectSwitching) && !get(logoutInProgress)
    ? { scope: sessionScopeKey(state), userId: state.userId, projectId: state.projectId } : null;
}

async function request<T>(owner: HubRunOwner, signal: AbortSignal, path: string,
  method: 'GET' | 'POST' | 'DELETE' = 'GET', body?: object): Promise<T> {
  const changed = new AbortController();
  const checkOwner = () => {
    if (currentHubRunOwner()?.scope !== owner.scope) changed.abort();
  };
  // Abort is sticky, including a same-tick switch away and back. Bearer rotation alone is not an owner change.
  const stop = [auth.subscribe(checkOwner), authReady.subscribe(checkOwner), projectSwitching.subscribe(checkOwner), logoutInProgress.subscribe(checkOwner)];
  const bounded = AbortSignal.any([signal, changed.signal, AbortSignal.timeout(30_000)]);
  const sentAt = Date.now();
  const accepted = (response: unknown) => {
    if (method !== 'GET') publishMutation({ method, path: `${root}${path}`, body, response, token: undefined, projectId: owner.projectId, sentAt, answeredAt: Date.now() });
  };
  try {
    bounded.throwIfAborted();
    const response = await fetchWithAuth(`${root}${path}`, {
      method, signal: bounded, credentials: 'include', redirect: 'error', cache: 'no-store',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    }, get(auth).token ?? undefined, owner.projectId, {
      replayOnUnauthorized: method === 'GET', beforeDispatch: () => bounded.throwIfAborted(),
    });
    bounded.throwIfAborted();
    if (!response.ok) {
      const envelope = await response.json().catch(() => null);
      bounded.throwIfAborted();
      const detail = envelope?.error?.message ?? envelope?.detail ?? response.statusText;
      throw new HubRunError(response.status, retryDeadline(response.headers.get('Retry-After')),
        (typeof detail === 'string' ? detail : JSON.stringify(detail)) || String(response.status));
    }
    // A delete answers 204 with no body.
    if (response.status === 204) { accepted(undefined); return undefined as T; }
    const result: T = await response.json();
    bounded.throwIfAborted();
    accepted(result);
    return result;
  } finally { stop.forEach(unsubscribe => unsubscribe()); }
}

export function hubRunApi(owner: HubRunOwner, signal: AbortSignal) {
  const read = <T>(path: string) => request<T>(owner, signal, path);
  return {
    me: () => read<HubMe>('/me'),
    jobs: () => read<HubImageJob[]>('/image-jobs?limit=100'),
    job: (id: string) => read<HubImageJob>(`/image-jobs/${encodeURIComponent(id)}`),
    deleteJob: (id: string) => request<void>(owner, signal, `/image-jobs/${encodeURIComponent(id)}`, 'DELETE'),
    build: (intent: HubBuildIntent, request_id: string) => request<HubImageJob>(owner, signal, buildPaths[intent.kind], 'POST', { ...intent.body, request_id }),
    options: () => read<HubInstanceOptions>('/instance-options'),
    instances: () => read<HubRunInstance[]>('/instances?limit=100'),
    instance: (id: string) => read<HubRunInstance>(instancePath(id)),
    connection: (id: string) => read<unknown>(`${instancePath(id)}/connection`),
    run: (intent: HubRunIntent, request_id: string) => request<HubRunInstance>(owner, signal, '/instances', 'POST', { ...intent, request_id }),
    action: (row: HubRunInstance, action: Exclude<HubRunAction, 'renew'>) => {
      const path = instancePath(row.id);
      if (action === 'delete') return request<HubRunInstance>(owner, signal, path, 'DELETE');
      if (action === 'start' || action === 'removeVolume') {
        return request<HubRunInstance>(owner, signal, `${path}/advance`, 'POST', {
          operation: action === 'start' ? 'create-server' : 'delete-volume', request_id: row.request_id, boot_volume_id: row.boot_volume_id,
        });
      }
      return request<HubRunInstance>(owner, signal, `${path}/${action}`, 'POST');
    },
    renew: (id: string) => request<HubRenewal>(owner, signal, `${instancePath(id)}/lifecycle/renew`, 'POST'),
  };
}
