import { expect, it } from 'vitest';
import { mockPalimpsestHubImages } from './palimpsestHubImages';

const root = '/api/v1/palimpsest/hub';
const call = (method: string, path: string) => mockPalimpsestHubImages(method, `${root}${path}`, 'user', 'project');
const ids = () => (call('GET', '/published-images') as { items: { id: string }[] }).items.map((row) => row.id);

it('removes a deleted upload and finished build from the demo lists, and refuses nothing else silently', () => {
	expect(call('GET', '/me')).toMatchObject({ user_id: 'user', project_id: 'project', capabilities: { upload: true } });
	expect(call('DELETE', '/published-images/mock-hub-image-shared')).toBeUndefined();
	expect(call('DELETE', '/published-images/mock-hub-image-upload')).toBeNull();
	expect(call('DELETE', '/image-jobs/mock-hub-job-1')).toBeNull();
	expect(ids()).toEqual(['mock-hub-image-shared']);
	expect(call('GET', '/image-jobs')).toEqual([]);
	expect(call('GET', '/layers')).toBeUndefined();
});
