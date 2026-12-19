import { ApiError, type api } from './client';
import type { DbInstance } from '$lib/types/database';

export function isDatabaseInstanceTransition(status: string): boolean {
	switch (status.toUpperCase()) {
		case 'BUILD':
		case 'BUILDING':
		case 'REBOOT':
		case 'RESIZE':
		case 'BACKUP':
		case 'PROMOTE':
		case 'EJECT':
		case 'UPGRADE':
		case 'DETACH':
		case 'DELETING':
			return true;
		default: return false;
	}
}

export async function readDatabaseInstanceStatus(
	client: Pick<typeof api, 'get'>, base: string, id: string,
	token: string | undefined, project: string | undefined, signal: AbortSignal,
): Promise<DbInstance | null> {
	try {
		const detail = await client.get<DbInstance>(
			`${base}/${encodeURIComponent(id)}`, token, project, { cache: 'no-store', signal, suppressAuthRedirect: true },
		);
		if (detail?.id !== id || typeof detail.status !== 'string' || !detail.status) throw new TypeError('Invalid database instance status response');
		return detail;
	} catch (error) {
		if (error instanceof ApiError && error.status === 404) return null;
		throw error;
	}
}
