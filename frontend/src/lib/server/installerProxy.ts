import { env } from 'node:process';
import { error } from '@sveltejs/kit';

/**
 * Proxy one fixed public install script that the backend renders with this deployment's public URLs.
 * Only the cache validator is forwarded: never the browser origin, cookies or credentials.
 */
export async function proxyInstaller(filename: string, request: Request, unavailable: string): Promise<Response> {
	const headers = new Headers();
	const etag = request.headers.get('if-none-match');
	if (etag !== null) headers.set('if-none-match', etag);

	let upstream: Response;
	try {
		const url = new URL(`/api/v1/install/${filename}`, env.BACKEND_INTERNAL_ORIGIN || 'http://127.0.0.1:8000');
		upstream = await fetch(url, { method: request.method, headers, redirect: 'error', signal: AbortSignal.timeout(5000) });
	} catch {
		error(502, unavailable);
	}
	if (upstream.status !== 304 && (upstream.status !== 200 || upstream.headers.get('content-type') !== 'text/plain; charset=utf-8')) {
		await upstream.body?.cancel();
		error(502, unavailable);
	}

	const responseHeaders = new Headers({ 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff' });
	for (const name of ['content-type', 'etag']) {
		const value = upstream.headers.get(name);
		if (value !== null) responseHeaders.set(name, value);
	}
	return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}
