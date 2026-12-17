import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from './+server';

const requestEvent = (init?: RequestInit) => ({
	request: new Request('https://cloud.example.com/install-gpu-monitoring.sh', init),
}) as Parameters<typeof GET>[0];

afterEach(() => {
	vi.unstubAllEnvs();
	vi.unstubAllGlobals();
});

describe('public GPU installer download', () => {
	it('serves the backend-rendered installer without forwarding the browser host or credentials', async () => {
		vi.stubEnv('BACKEND_INTERNAL_ORIGIN', 'http://backend.test:8000');
		const fetch = vi.fn().mockResolvedValue(new Response("served_afterglow_url='https://cloud.example.com'\n", {
			headers: { 'content-type': 'text/plain; charset=utf-8', etag: '"v1"' },
		}));
		vi.stubGlobal('fetch', fetch);
		const response = await GET(requestEvent({ headers: { cookie: 'session', host: 'evil.example' } }));
		const [[url, options]] = fetch.mock.calls;
		expect(url.href).toBe('http://backend.test:8000/api/v1/install/install-gpu-monitoring.sh');
		expect([...options.headers]).toEqual([]);
		expect(response.status).toBe(200);
		expect(await response.text()).toContain("served_afterglow_url='https://cloud.example.com'");
		expect(response.headers.get('etag')).toBe('"v1"');
	});

	it('fails closed when the backend does not return the script', async () => {
		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html></html>', { headers: { 'content-type': 'text/html' } })));
		await expect(GET(requestEvent())).rejects.toMatchObject({ status: 502 });
	});
});
