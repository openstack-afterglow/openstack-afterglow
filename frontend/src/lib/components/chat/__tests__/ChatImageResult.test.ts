import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import { auth } from '$lib/stores/auth';
import { imageStudioApi } from '$lib/api/imageStudio';
import ChatWindow from '../ChatWindow.svelte';

const initialAuth = get(auth);
afterEach(() => {
	cleanup();
	auth.set(initialAuth);
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

it('shows a durable generate_image tool result in the conversation without expanding tool activity', async () => {
	auth.set({ ...initialAuth, token: 'test-token', projectId: 'project-1', userId: 'user-1' });
	const download = vi.spyOn(imageStudioApi, 'download').mockResolvedValue(new Blob(['binary fixture'], { type: 'image/png' }));
	const revokeObjectURL = vi.fn();
	const BrowserURL = URL;
	vi.stubGlobal('URL', Object.assign(class extends BrowserURL {}, { createObjectURL: () => 'blob:chat-generated', revokeObjectURL }));
	const asset = { type: 'image', asset_id: 'generated-asset', mime_type: 'image/png', name: 'cat.png', width: 1024, height: 1024 };
	const view = render(ChatWindow, {
		activePath: [{
			id: 'assistant-1', conversation_id: 'conversation-1', parent_id: null, role: 'assistant',
			content: '고양이 이미지를 만들었어요.', created_at: null,
			parts: [
				{ type: 'tool_result', call_id: 'image-1', name: 'generate_image', is_error: false, content: [asset] },
				asset,
				{ type: 'tool_result', call_id: 'image-2', name: 'generate_image', is_error: true, content: [{ ...asset, asset_id: 'failed-output' }] }
			]
		}],
		models: [], onCopy: () => {}, onRegenerate: () => {}, onRetry: () => {}, onFork: () => {}, onSwitchVersion: () => {}
	});
	const image = await screen.findByRole('img', { name: '생성된 이미지' });
	expect(image.getAttribute('src')).toBe('blob:chat-generated');
	expect(download).toHaveBeenCalledExactlyOnceWith('generated-asset', { token: 'test-token', projectId: 'project-1' }, expect.any(AbortSignal));
	view.unmount();
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:chat-generated');
});
