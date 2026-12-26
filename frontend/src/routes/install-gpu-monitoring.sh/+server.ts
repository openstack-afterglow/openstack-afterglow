import { proxyInstaller } from '$lib/server/installerProxy';
import type { RequestHandler } from './$types';

// The backend renders the canonical installer with this deployment's public origin as its default
// Afterglow URL, so `curl -o … https://<afterglow>/install-gpu-monitoring.sh` registers with this server.
export const GET: RequestHandler = ({ request }) =>
	proxyInstaller('install-gpu-monitoring.sh', request, 'GPU installer service unavailable');

export const HEAD = GET;
