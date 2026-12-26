import { getMockupState } from './state';

const CREATED_AT = '2026-11-08T00:00:00Z';
const root = '/api/v1/palimpsest/hub';
// Keyed by the mock state object, so a tutorial reset restores the deleted rows.
const removed = new WeakMap<object, Set<string>>();

// Synthetic Hub images and finished builds for the deletion screens. Returns undefined for paths this module does not own.
export function mockPalimpsestHubImages(method: string, path: string, userId: string, projectId: string): unknown | undefined {
	if (!path.startsWith(`${root}/`)) return undefined;
	const state = getMockupState();
	const gone = removed.get(state) ?? new Set<string>();
	removed.set(state, gone);
	const rest = path.slice(root.length);
	const image = (id: string, name: string, mine: boolean) => ({
		id, name, project_id: projectId, visibility: mine ? 'private' : 'public', created_at: CREATED_AT, ...(mine && { created_by: userId }),
	});
	const jobs = [{
		id: 'mock-hub-job-1', request_id: 'mock-hub-build-1', name: 'sample-build', status: 'complete', kind: 'registry',
		visibility: 'private', created_at: CREATED_AT, published_image_id: 'mock-hub-image-build',
	}].filter((row) => !gone.has(row.id));
	if (method === 'GET' && rest === '/me') return {
		user_id: userId, project_id: projectId, project_name: 'Sample Cloud Demo', roles: ['member'], is_system_admin: false,
		capabilities: { inventory: true, download: true, upload: true, delete: false, build: false },
	};
	if (method === 'GET' && rest === '/published-images') return {
		items: [
			image('mock-hub-image-upload', 'sample-upload', true),
			...(gone.has('mock-hub-job-1') ? [] : [image('mock-hub-image-build', 'sample-build', true)]),
			image('mock-hub-image-shared', 'shared-base', false),
		].filter((row) => !gone.has(row.id)),
	};
	if (method === 'GET' && rest === '/image-jobs') return jobs;
	const jobId = rest.match(/^\/image-jobs\/([^/]+)$/)?.[1];
	if (method === 'GET' && jobId) return jobs.find((row) => row.id === jobId);
	const deleted = method === 'DELETE' ? rest.match(/^\/(?:published-images|image-jobs)\/([^/]+)$/)?.[1] : undefined;
	if (deleted === 'mock-hub-image-upload' || deleted === 'mock-hub-job-1') {
		gone.add(deleted);
		return null;
	}
	return undefined;
}
