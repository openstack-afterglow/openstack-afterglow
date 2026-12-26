import type { SystemAccountIdentity } from '$lib/types/common';
import { api } from './client';
import type { ExperienceContext } from '$lib/utils/experience';

export interface AdminDomain {
  id: string;
  name: string;
  kind?: 'account' | 'personal' | 'organization' | 'legacy';
  enabled: boolean;
  description?: string | null;
}
export interface DomainDraft { name: string; description: string; enabled: boolean }
export interface AdminAuthority { token?: string; projectId?: string }
export type ObservationState = 'ready' | 'partial' | 'unavailable' | 'disabled' | 'denied' | 'unlimited';
export type DomainWindow = '24h' | '7d' | '30d';
export interface DomainMonitoring {
  domain: AdminDomain;
  directory: { users: number; projects: number };
  resources: Array<{ service: string; metric: string; kind: 'count' | 'utilization' | 'allocation'; value: number | null; unit: string; status: ObservationState; error?: string }>;
  requests: { state: ObservationState; window: DomainWindow; total: number | null; errors: number | null; services: Array<{ service: string; requests: number; errors: number }>; timeline: Array<{ at: string; requests: number; errors: number }> | null };
  logins: { state: ObservationState; successes: number | null; recorded_failures: number | null; failure_history: 'not_collected'; timeline: Array<{ at: string; successes: number; recorded_failures: number }> | null };
  sessions: { state: ObservationState; valid_count: number | null; observed_recent_count: number | null; unattributed_count: number | null; online_count: null };
  activity: { state: ObservationState; recent_users: number | null; events: number | null; last_seen: string | null; hour_distribution: Array<{ hour: number; events: number }> | null };
  coverage: { window: DomainWindow; observed_at: string; partial: boolean; notes: string[] };
}
export interface DomainCandidate extends SystemAccountIdentity { id: string; name: string; email: string; domain_id: string; enabled: boolean }
export type InviteAccess = 'default_reader' | 'domain_only';
export type InviteRole = 'project_reader' | 'project_member' | 'project_admin';
export interface DomainInviteOptions {
  domain_id: string;
  users: Array<{ id: string; name: string; email: string; domain_id: string; domain_name: string; joined: boolean }>;
  projects: Array<{ id: string; name: string }>;
  project_roles: InviteRole[];
  default_available: boolean;
}
export interface DomainInvite { user_id: string; access: InviteAccess; projects: Array<{ project_id: string; role: InviteRole }> }
export interface DomainManager extends SystemAccountIdentity {
  user_id: string; user_name: string; user_domain_id: string | null; role_id: string; role_name: string; direct?: boolean;
}
export interface DomainManagers {
  items: DomainManager[];
  roles: Array<{ id: string; name: string; grantable: boolean }>;
  default_project_id?: string | null;
  owner_user_id?: string | null;
}
export function domainPath(path: string, domainId: string): string {
  const [pathname, query = ''] = path.split('?');
  const params = new URLSearchParams(query);
  params.set('domain_id', domainId);
  return `${pathname}?${params}`;
}
export const domainsApi = {
  list: ({ token, projectId }: AdminAuthority, opts?: { refresh?: boolean; experience?: ExperienceContext }) => {
    const request = opts?.experience ? api.withExperience(opts.experience) : api;
    return opts?.refresh
      ? request.get<{ items: AdminDomain[] }>('/api/v1/admin/domains', token, projectId, { refresh: true })
      : request.get<{ items: AdminDomain[] }>('/api/v1/admin/domains', token, projectId);
  },
  create: (draft: DomainDraft, { token, projectId }: AdminAuthority) => api.post<AdminDomain>('/api/v1/admin/domains', draft, token, projectId),
  update: (id: string, draft: DomainDraft, { token, projectId }: AdminAuthority) => api.patch<AdminDomain>(`/api/v1/admin/domains/${encodeURIComponent(id)}`, draft, token, projectId),
  monitoring: (id: string, window: DomainWindow, { token, projectId }: AdminAuthority) => api.get<DomainMonitoring>(`/api/v1/admin/domains/${encodeURIComponent(id)}/monitoring?window=${window}`, token, projectId),
  members: (id: string, { token, projectId }: AdminAuthority) => api.get<{ domain_id: string; items: DomainCandidate[] }>(`/api/v1/admin/domains/${encodeURIComponent(id)}/members`, token, projectId, { refresh: true }),
  inviteOptions: (id: string, { token, projectId }: AdminAuthority) => api.get<DomainInviteOptions>(`/api/v1/admin/domains/${encodeURIComponent(id)}/invite-options`, token, projectId, { refresh: true }),
  invite: (id: string, body: DomainInvite, { token, projectId }: AdminAuthority) => api.post<void>(`/api/v1/admin/domains/${encodeURIComponent(id)}/members`, body, token, projectId, { replayOnUnauthorized: false }),
  managers: (id: string, { token, projectId }: AdminAuthority) => api.get<DomainManagers>(`/api/v1/admin/domains/${encodeURIComponent(id)}/managers`, token, projectId, { refresh: true }),
  grantManager: (id: string, user_id: string, role_id: string, { token, projectId }: AdminAuthority) => api.post<DomainManagers>(`/api/v1/admin/domains/${encodeURIComponent(id)}/managers`, { user_id, role_id }, token, projectId, { replayOnUnauthorized: false }),
  revokeManager: (id: string, user_id: string, role_id: string, { token, projectId }: AdminAuthority) => api.delete<void>(`/api/v1/admin/domains/${encodeURIComponent(id)}/managers?${new URLSearchParams({ user_id, role_id })}`, token, projectId, { replayOnUnauthorized: false }),
  designateOwner: (id: string, user_id: string, { token, projectId }: AdminAuthority) => api.put<{ domain_id: string; owner_user_id: string }>(`/api/v1/admin/domains/${encodeURIComponent(id)}/owner`, { user_id }, token, projectId, { replayOnUnauthorized: false }),
};
