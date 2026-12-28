import { beforeEach, describe, expect, it, vi } from 'vitest';

const fetchWithAuth = vi.hoisted(() => vi.fn());
const downloadChatAsset = vi.hoisted(() => vi.fn());
vi.mock('../client', () => ({
	ApiError: class ApiError extends Error {
		constructor(public status: number, message: string) { super(message); }
	},
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
	fetchWithAuth
}));
vi.mock('../chatAttachments', () => ({ downloadChatAsset, uploadChatAttachment: vi.fn() }));

import { imageRendition, imageStudioApi } from '../imageStudio';

const scope = { token: 'token', projectId: 'project-1' };
const asset = { asset_id: 'asset-1', mime_type: 'image/png' };
const listed = { ...asset, thumbnail_url: '/thumb', preview_url: '/preview' };
const ok = () => new Response('x', { status: 200, headers: { 'content-type': 'image/webp' } });
const path = '/api/v1/chat/images/gallery/run-1/assets/asset-1';

beforeEach(() => vi.clearAllMocks());

describe('image renditions', () => {
	it('asks for a smaller copy only when the server lists one', () => {
		expect(imageRendition(asset, 'thumb')).toEqual({ key: 'asset:asset-1', mime: 'image/png' });
		expect(imageRendition(listed, 'thumb')).toEqual({ variant: 'thumb', key: 'thumb:asset-1', mime: ['image/webp', 'image/png'] });
		expect(imageRendition(listed, 'preview')).toMatchObject({ variant: 'preview', key: 'preview:asset-1' });
	});

	it('lets the browser cache gallery images and falls back to the full file', async () => {
		fetchWithAuth.mockResolvedValueOnce(ok());
		const signal = new AbortController().signal;
		await imageStudioApi.galleryAsset('run-1', 'asset-1', scope, signal, 'thumb');
		// No `cache` option: the server's private headers decide.
		expect(fetchWithAuth.mock.calls).toEqual([[`${path}?variant=thumb`, { signal }, 'token', 'project-1']]);

		fetchWithAuth.mockReset().mockResolvedValueOnce(new Response(null, { status: 422 })).mockResolvedValueOnce(ok());
		await imageStudioApi.galleryAsset('run-1', 'asset-1', scope, signal, 'preview');
		expect(fetchWithAuth.mock.calls.map(([url]) => url)).toEqual([`${path}?variant=preview`, path]);

		fetchWithAuth.mockReset().mockResolvedValue(new Response(null, { status: 404 }));
		await expect(imageStudioApi.galleryAsset('run-1', 'asset-1', scope, signal)).rejects.toMatchObject({ status: 404 });
		expect(fetchWithAuth).toHaveBeenCalledTimes(1);
	});

	it('does not ask again for a download nobody waits for', async () => {
		const request = new AbortController();
		downloadChatAsset.mockImplementationOnce(async () => { request.abort(); throw new Error('aborted'); });
		await expect(imageStudioApi.download('asset-1', scope, request.signal, 'thumb')).rejects.toThrow('aborted');
		expect(downloadChatAsset).toHaveBeenCalledTimes(1);

		downloadChatAsset.mockReset().mockRejectedValueOnce(new Error('400')).mockResolvedValueOnce(new Blob(['x']));
		await imageStudioApi.download('asset-1', scope, new AbortController().signal, 'thumb');
		expect(downloadChatAsset.mock.calls.map(([, options]) => options.variant)).toEqual(['thumb', undefined]);
	});
});
