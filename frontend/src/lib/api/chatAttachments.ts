/**
 * Scanned canonical chat assets. The API returns an opaque asset id; object keys
 * and signed URLs never cross the browser boundary.
 */
import { fetchWithAuth } from './client';
import { requireLumenCapability } from './lumenAccess';
import { t } from '$lib/i18n/ns/chat-settings';
import type { ExperienceContext } from '$lib/utils/experience';

/** Backend asset metadata plus local upload state. */
export interface ChatAttachment {
	assetId?: string;
	mime: string;
	name: string;
	previewUrl?: string;
	status: 'uploading' | 'done' | 'error';
}

export interface AttachmentRef {
	id: string;
	mime_type: string;
	name: string;
}

const CHAT_IMAGE_MIME_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

export function isChatImageMime(mime: string): boolean {
	return CHAT_IMAGE_MIME_TYPES.has(mime);
}

export function isChatDocumentMime(mime: string): boolean {
	return mime === 'application/pdf';
}

/** Mark a successfully scanned upload as ready for a subsequent chat run. */
export function completeChatAttachment(item: ChatAttachment, ref: AttachmentRef): ChatAttachment {
	return {
		...item,
		assetId: ref.id,
		mime: ref.mime_type,
		name: ref.name,
		status: 'done'
	};
}

export function toInputParts(items: ChatAttachment[]) {
	return items
		.filter(
			(item): item is ChatAttachment & { assetId: string } =>
				item.status === 'done' &&
				Boolean(item.assetId) &&
				(isChatImageMime(item.mime) || isChatDocumentMime(item.mime))
		)
		.map((item) => ({
			type: isChatImageMime(item.mime) ? ('image' as const) : ('document' as const),
			asset_id: item.assetId
		}));
}

interface UploadOptions {
	token?: string;
	projectId?: string;
	signal?: AbortSignal;
	experience?: ExperienceContext;
}

interface DownloadOptions {
	token?: string;
	projectId?: string;
	signal?: AbortSignal;
	experience?: ExperienceContext;
}

/** Upload a supported image or PDF through the scanned asset pipeline. */
export async function uploadChatAttachment(
	file: File,
	{ token, projectId, signal, experience }: UploadOptions = {}
): Promise<AttachmentRef> {
	requireLumenCapability('lumen-assets_editor', token, projectId);
	const form = new FormData();
	form.append('file', file);

	const res = await fetchWithAuth('/api/v1/chat/assets', {
		method: 'POST',
		body: form,
		signal
	}, token, projectId, { experience });
	if (!res.ok) {
		let detail = res.statusText;
		try {
			const responseText = await res.text();
			if (responseText) detail = responseText;
		} catch {
			/* ignore */
		}
		throw new Error(detail || t('attachments.uploadFailed', { status: res.status }));
	}

	const payload = (await res.json()) as AttachmentRef;
	return { id: payload.id, mime_type: payload.mime_type, name: payload.name };
}


/** Stream an owned asset through the authenticated same-origin BFF. */
export async function downloadChatAsset(
	assetId: string,
	{ token, projectId, signal, experience, variant }: DownloadOptions & { variant?: 'thumb' | 'preview' } = {}
): Promise<Blob> {
	const res = await fetchWithAuth(
		`/api/v1/chat/assets/${encodeURIComponent(assetId)}/download${variant ? `?variant=${variant}` : ''}`,
		{ signal },
		token,
		projectId,
		{ experience }
	);
	if (!res.ok) throw new Error(t('attachments.downloadFailed', { status: res.status }));
	return res.blob();
}
