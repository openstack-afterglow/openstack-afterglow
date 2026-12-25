import { beforeEach, describe, expect, it, vi } from 'vitest';
import { credentialRequest } from '../adminCredentials';
import type { ExperienceContext } from '$lib/utils/experience';
const { fetchAuth } = vi.hoisted(() => ({ fetchAuth: vi.fn() }));
vi.mock('$lib/api/client', () => ({ fetchWithAuth: fetchAuth }));
const authority = { token: 'caller-token', userId: 'caller', projectId: 'project', admin: true, ready: true };
beforeEach(() => fetchAuth.mockReset());

describe('sensitive credential transport', () => {
  it('fetches explicit blob details anew, and sends the path as it is', async () => {
    fetchAuth.mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ id: 'credential', blob: 'sensitive' }), { status: 200 })));
    const path = '/api/v1/admin/user-credentials/credential?sensitive=true&user_id=owner';
    const first = await credentialRequest(path, authority);
    const second = await credentialRequest(path, authority);
    expect(first).toEqual(second); expect(fetchAuth).toHaveBeenCalledTimes(2);
    for (const [url, options, token, project] of fetchAuth.mock.calls) {
      expect(url).toBe(path);
      expect(options.cache).toBe('no-store'); expect(token).toBe('caller-token'); expect(project).toBe('project');
    }
  });
  it('preserves native denial separately without displaying arbitrary upstream content', async () => {
    fetchAuth.mockResolvedValue(new Response(JSON.stringify({ detail: 'credential_native_denied' }), { status: 403 }));
    await expect(credentialRequest('/api/v1/admin/user-credentials', authority)).rejects.toMatchObject({ status: 403, code: 'credential_native_denied' });
    fetchAuth.mockResolvedValue(new Response(JSON.stringify({ detail: 'provider-secret-or-token' }), { status: 503 }));
    await expect(credentialRequest('/api/v1/admin/user-credentials', authority)).rejects.toMatchObject({ status: 503, message: 'credential_unavailable' });
  });
  it('preserves explicit platform-admin denial for authority revocation', async () => {
    fetchAuth.mockResolvedValue(new Response(JSON.stringify({ detail: 'credential_admin_denied' }), { status: 403 }));
    await expect(credentialRequest('/api/v1/admin/user-credentials', authority)).rejects.toMatchObject({ status: 403, code: 'credential_admin_denied' });
  });
  it('does not infer platform-admin revocation from an unclassified native 403', async () => {
    fetchAuth.mockResolvedValue(new Response('Forbidden', { status: 403 }));
    await expect(credentialRequest('/api/v1/admin/users', authority)).rejects.toMatchObject({ status: 403, code: 'credential_native_denied' });
  });
  it('sends delete and patch without reading a delete body or altering native JSON string blobs', async () => {
    fetchAuth.mockResolvedValue(new Response(null, { status: 204 }));
    expect(await credentialRequest('/api/v1/admin/user-credentials/id', authority, 'DELETE')).toBeUndefined();
    fetchAuth.mockResolvedValue(new Response('{}', { status: 200 }));
    await credentialRequest('/api/v1/admin/user-credentials/id', authority, 'PATCH', { blob: '{"access":"a","secret":"s"}' });
    const last = fetchAuth.mock.calls.at(-1)!;
    expect(JSON.parse(last[1].body).blob).toBe('{"access":"a","secret":"s"}');
  });
  it('forwards only the captured source context alongside sensitive transport without deriving metadata from its body', async () => {
    const experience: ExperienceContext = {
      segmentId: '00000000-0000-4000-8000-000000000001', pageViewId: '00000000-0000-4000-8000-000000000002',
      actionId: '00000000-0000-4000-8000-000000000003', traceId: '00000000-0000-4000-8000-000000000004',
      spanId: '00000000-0000-4000-8000-000000000005', route: '/admin/user-credentials',
      feature: 'admin', action: 'update', component: 'resource.detail',
    };
    fetchAuth.mockResolvedValue(new Response('{}', { status: 200 }));
    await credentialRequest('/api/v1/admin/user-credentials/id', authority, 'PATCH', { blob: 'private-input' }, experience);
    expect(fetchAuth.mock.calls[0][4]).toEqual({ experience });
    expect(fetchAuth.mock.calls[0][4].experience).toBe(experience);
    expect(JSON.stringify(fetchAuth.mock.calls[0][4])).not.toContain('private-input');
  });
});
