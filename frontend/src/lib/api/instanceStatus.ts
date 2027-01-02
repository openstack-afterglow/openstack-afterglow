import { api, ApiError } from '$lib/api/client';
import type { InstanceStatus } from '$lib/types/compute';

export async function readInstanceStatus(
	id: string,
	adminMode: boolean,
	token: string | undefined,
	projectId: string | undefined,
	signal: AbortSignal,
): Promise<InstanceStatus | null> {
	try {
		const result = await api.get<unknown>(`/api/v1/${adminMode ? 'admin/' : ''}instances/${id}/status`, token, projectId, { cache: 'no-store', signal });
		if (!result || typeof result !== 'object'
			|| !('id' in result) || typeof result.id !== 'string'
			|| !('project_id' in result) || (result.project_id !== null && typeof result.project_id !== 'string')
			|| !('status' in result) || typeof result.status !== 'string'
			|| !('task_state' in result) || (result.task_state !== null && typeof result.task_state !== 'string')) {
			throw new TypeError('Invalid instance status response');
		}
		return { id: result.id, project_id: result.project_id, status: result.status, task_state: result.task_state };
	} catch (error) {
		// A generic 404 can mean an older server does not expose this route.
		if (error instanceof ApiError && error.status === 404 && error.code === 'instance_not_found') return null;
		throw error;
	}
}
