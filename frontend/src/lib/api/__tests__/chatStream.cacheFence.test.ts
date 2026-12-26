import '../../components/chat/__tests__/lumenPermissionFixture';
import { afterEach, expect, it, vi } from 'vitest';

// The response cache only exists in the browser; chat runs reach Lumen through fetchWithAuth.
vi.mock('$app/environment', () => ({ browser: true, dev: false, building: false, version: 'test' }));
vi.mock('../lumenAccess', () => ({ requireLumenCapability: vi.fn() }));

afterEach(() => { vi.restoreAllMocks(); });

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const descriptor = {
	run_id: 'run-1', conversation_id: 'c-1', temp_thread_id: null, status: 'queued', run_kind: 'completion',
	events_url: '/v1/runs/run-1/events', cancel_url: '/v1/runs/run-1/cancel',
};

it.each(['create', 'cancel'] as const)('a chat run %s drops cached reads so the next active-run read hits the network', async (action) => {
	const { api } = await import('../client');
	const { cancelChatRun, createChatRun, parseChatRunDescriptor } = await import('../chatStream');
	const fetchMock = vi.spyOn(globalThis, 'fetch')
		.mockResolvedValueOnce(json({ active_runs: { status: 200, body: [] } }))
		.mockResolvedValueOnce(action === 'create' ? json(descriptor, 202) : json({ status: 'canceled' }))
		.mockResolvedValueOnce(json([{ run_id: 'run-1' }]));
	const runs = '/api/v1/chat/runs?active=true';
	// Even a section explicitly kept warm must not outlive a run mutation in its scope.
	api.prefetchBundle('/api/v1/chat/bootstrap', 'token', 'project', { active_runs: runs }, { warm: ['active_runs'] });
	await expect(api.get(runs, 'token', 'project')).resolves.toEqual([]);

	if (action === 'create') await createChatRun('/api/v1/chat/runs', {}, { token: 'token', projectId: 'project' });
	else await cancelChatRun(parseChatRunDescriptor(descriptor), { token: 'token', projectId: 'project' });

	await expect(api.get(runs, 'token', 'project')).resolves.toEqual([{ run_id: 'run-1' }]);
	expect(fetchMock).toHaveBeenCalledTimes(3);
	expect(new URL(String(fetchMock.mock.calls[2][0])).pathname).toBe('/api/v1/chat/runs');
});
