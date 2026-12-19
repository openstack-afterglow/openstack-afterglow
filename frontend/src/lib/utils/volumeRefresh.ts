import { api, ApiError } from '$lib/api/client';
import type { AdminVolumeDetail, Volume } from '$lib/types/volume';

export const ADMIN_VOLUME_REFRESH_KEY = 'admin-volumes';

const transitions: Record<string, true> = {
	creating: true, deleting: true, extending: true, attaching: true, detaching: true,
	'backing-up': true, restoring: true, 'restoring-backup': true, downloading: true,
	retyping: true, migrating: true, uploading: true, reverting: true,
};

export function isVolumeTransition(status: string): boolean {
	return Object.hasOwn(transitions, status.toLowerCase().replaceAll('_', '-'));
}

export function readVolumeForRefresh(id: string, token: string | undefined, projectId: string | undefined, signal: AbortSignal): Promise<Volume | null>;
export function readVolumeForRefresh(id: string, token: string | undefined, projectId: string | undefined, signal: AbortSignal, admin: true): Promise<AdminVolumeDetail | null>;
export async function readVolumeForRefresh(id: string, token: string | undefined, projectId: string | undefined, signal: AbortSignal, admin = false) {
	try {
		return await api.get<Volume | AdminVolumeDetail>(`/api/v1/${admin ? 'admin/' : ''}volumes/${encodeURIComponent(id)}`, token, projectId, { cache: 'no-store', signal });
	} catch (error) {
		if (error instanceof ApiError && error.status === 404) return null;
		throw error;
	}
}
