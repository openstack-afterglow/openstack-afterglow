import { ApiError, type api } from './client';
import type { ZunContainerDetail } from '$lib/types/zunContainer';

export function isContainerTransition(status: string): boolean {
	switch (status.toLowerCase()) {
		case 'creating':
		case 'deleting':
		case 'rebuilding':
		case 'restarting':
			return true;
		default: return false;
	}
}

export async function readContainerStatus(
	client: Pick<typeof api, 'get'>, base: string, id: string,
	token: string | undefined, project: string | undefined, signal: AbortSignal,
): Promise<(ZunContainerDetail & { project_id?: string | null }) | null> {
	try {
		const detail = await client.get<ZunContainerDetail & { project_id?: string | null }>(
			`${base}/${encodeURIComponent(id)}`, token, project, { cache: 'no-store', signal, suppressAuthRedirect: true },
		);
		if (detail?.uuid !== id || typeof detail.status !== 'string' || !detail.status) throw new TypeError('Invalid container status response');
		return detail;
	} catch (error) {
		if (error instanceof ApiError && error.status === 404) return null;
		throw error;
	}
}
