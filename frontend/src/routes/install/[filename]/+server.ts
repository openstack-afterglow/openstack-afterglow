import { error } from '@sveltejs/kit';
import { proxyInstaller } from '$lib/server/installerProxy';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, request }) => {
	const filename = params.filename;
	if (filename !== 'lumen.sh' && filename !== 'lumen.ps1') error(404);
	return proxyInstaller(filename, request, 'Lumen installer service unavailable');
};

export const HEAD = GET;
