import { t } from '$lib/i18n/ns/chat-studio';
import { api, ApiError, fetchWithAuth } from './client';
import { requireLumenCapability } from './lumenAccess';
import { downloadChatAsset, uploadChatAttachment } from './chatAttachments';
import type { AvailableModel } from './chatTree';
import type { ExperienceContext } from '$lib/utils/experience';
import { mediaGateReadiness } from './mediaReadiness';
import { decodeFrames } from './chatStream';
import { parseChatRunEvent, type ChatRunEvent } from './chatContracts';

export interface ImageModel extends AvailableModel {
	provider_api_key_configured?: boolean;
}

export type ImageRunStatus = 'queued' | 'running' | 'waiting_resource' | 'finalizing' | 'completed' | 'failed' | 'canceled';
export interface ImageOutputAsset {
	asset_id: string;
	mime_type: string;
	size_bytes: number;
	download_url: string;
}
export interface ImageRun {
	run_id: string;
	status: ImageRunStatus;
	terminal: boolean;
	output_assets: ImageOutputAsset[];
	model_name?: string | null;
}
export type ImageUsage = Extract<ChatRunEvent, { type: 'usage.updated' }>['payload'];
export interface ImageRunDescriptor {
	run_id: string;
	status: ImageRunStatus;
}
export interface ImageSizeLimits {
	min_pixels: number;
	max_pixels: number;
	dimension_multiple: number;
	max_edge: number;
	max_aspect_ratio: number;
}
export interface ImageGifLimits {
	min_frame_count: number;
	max_frame_count: number;
	default_frame_count: number;
	min_frame_duration_ms: number;
	max_frame_duration_ms: number;
	default_frame_duration_ms: number;
	max_total_pixels: number;
	size_auto_supported?: boolean;
}
export interface ImageCapabilities {
	available_image_variants: string[];
	max_image_count: number;
	image_backgrounds?: string[];
	image_output_formats?: string[];
	image_complexities?: string[];
	image_custom_size?: ImageSizeLimits | null;
	image_gif?: ImageGifLimits | null;
	image_output_price_per_million?: string | null;
	image_svg_author_models?: { model: string; reasoning_efforts: string[] }[];
	image_moderation_options?: string[];
	max_image_input_count?: number;
	image_mask_supported?: boolean;
	image_markup_supported?: boolean;
	image_input_fidelities?: string[];
}
export interface ImageRequest {
	model_id: string;
	model_row_id?: number;
	prompt: string;
	size: string;
	quality: string;
	n: number;
	share?: boolean;
	style?: string;
	background?: string;
	output_format?: string;
	output_compression?: number;
	complexity?: string;
	frame_count?: number;
	frame_duration_ms?: number;
	moderation?: string;
	svg_model?: string;
	svg_reasoning_effort?: string;
}
export type ImageEditFields = ({ input_asset_id: string; input_asset_ids?: never } |
	{ input_asset_id?: never; input_asset_ids: string[] }) & {
	mask_asset_id?: string;
	markup_asset_id?: string;
	input_fidelity?: string;
};
export type ImageEditRequest = ImageRequest & ImageEditFields;
export interface ImageApiScope {
	token: string;
	projectId: string;
	experience?: ExperienceContext;
}

export type ImageGalleryView = 'shared' | 'mine';
export interface ImageGalleryAsset {
	asset_id: string;
	mime_type: string;
	width?: number | null;
	height?: number | null;
	url: string;
}
export interface ImageGalleryItem {
	run_id: string;
	created_at: string;
	is_mine: boolean;
	shared: boolean;
	owner_name: string | null;
	prompt: string;
	model: { id: number | string; name: string; display_name: string | null };
	options: Pick<ImageRequest, 'size' | 'quality' | 'n' | 'background' | 'output_format' | 'complexity' | 'moderation' | 'style'>;
	usage: { input_tokens: number; output_tokens: number; total_tokens: number; credits: string; cost_usd: string | null };
	images: ImageGalleryAsset[];
}
interface ImageGalleryPage {
	items: ImageGalleryItem[];
	next: string | null;
}

const imagesPath = '/api/v1/chat/images';

export function imageModelReadiness(model: ImageModel | undefined): string | null {
	if (!model) return t('imageStudioApi.selectModel');
	if (!model.provider_api_key_configured) return t('imageStudioApi.providerKeyMissing');
	const gate = model.capabilities?.feature_gates?.image_output;
	return mediaGateReadiness(gate);
}

export const imageStudioApi = {
	models: (scope: ImageApiScope, refresh = false) => api.get<ImageModel[]>('/api/v1/chat/models?model_kind=image', scope.token, scope.projectId, { refresh, experience: scope.experience }),
	capabilities: (modelId: number, scope: ImageApiScope, refresh = false) => api.get<ImageCapabilities>(`/api/v1/chat/capabilities?model_id=${encodeURIComponent(modelId)}&model_kind=image`, scope.token, scope.projectId, { refresh, experience: scope.experience }),
	gallery(view: ImageGalleryView, before: string | null, scope: ImageApiScope, signal: AbortSignal) {
		const query = new URLSearchParams({ view });
		if (before !== null) query.set('before', before);
		return api.get<ImageGalleryPage>(`${imagesPath}/gallery?${query}`, scope.token, scope.projectId, { cache: 'no-store', signal, replayOnUnauthorized: true });
	},
	share(runId: string, shared: boolean, scope: ImageApiScope, signal: AbortSignal) {
		requireLumenCapability('lumen-images_user', scope.token, scope.projectId);
		return api.put<ImageGalleryItem>(`${imagesPath}/runs/${encodeURIComponent(runId)}/share`, { shared }, scope.token, scope.projectId, { cache: 'no-store', signal });
	},
	async galleryAsset(runId: string, assetId: string, scope: ImageApiScope, signal: AbortSignal): Promise<Blob> {
		const path = `${imagesPath}/gallery/${encodeURIComponent(runId)}/assets/${encodeURIComponent(assetId)}`;
		const response = await fetchWithAuth(path, { cache: 'no-store', signal }, scope.token, scope.projectId);
		if (!response.ok) throw new ApiError(response.status, t('imageStudioApi.requestFailed', { status: response.status }));
		return response.blob();
	},
	/**
	 * The only source of gallery grid images. It returns the original file: the API has no
	 * thumbnail yet. Plug a preview endpoint in here and set `thumbnail` to true, so the grid
	 * and the detail viewer are cached apart.
	 */
	galleryThumbnail(runId: string, asset: ImageGalleryAsset): { thumbnail: boolean; load: (scope: ImageApiScope, signal: AbortSignal) => Promise<Blob> } {
		return { thumbnail: false, load: (scope, signal) => this.galleryAsset(runId, asset.asset_id, scope, signal) };
	},
	async submit(kind: 'generations' | 'edits', request: ImageRequest | ImageEditRequest, scope: ImageApiScope, idempotencyKey: string, signal?: AbortSignal): Promise<ImageRunDescriptor> {
		requireLumenCapability('lumen-images_user', scope.token, scope.projectId);
		const response = await fetchWithAuth(`/api/v1/chat/images/${kind}`, {
			method: 'POST',
			credentials: 'include',
			headers: { 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey },
			body: JSON.stringify(request),
			signal
		}, scope.token, scope.projectId, { experience: scope.experience });
		if (!response.ok) {
			const body = await response.json().catch(() => null);
			const detail = body?.detail;
			throw new ApiError(response.status, typeof detail === 'string' ? detail : t('imageStudioApi.requestFailed', { status: response.status }));
		}
		return response.json();
	},
	run: (runId: string, scope: ImageApiScope) => api.get<ImageRun>(`/api/v1/chat/runs/${encodeURIComponent(runId)}`, scope.token, scope.projectId, { refresh: true, experience: scope.experience }),
	async usage(runId: string, scope: ImageApiScope, signal: AbortSignal): Promise<ImageUsage | null> {
		requireLumenCapability('lumen-images_user', scope.token, scope.projectId);
		const response = await fetchWithAuth(`/api/v1/chat/runs/${encodeURIComponent(runId)}/events?after_seq=0`, {
			headers: { Accept: 'text/event-stream' }, signal
		}, scope.token, scope.projectId);
		if (!response.ok || !response.body) return null;
		let usage: ImageUsage | null = null;
		for await (const frame of decodeFrames(response.body)) {
			const value = JSON.parse(frame.data);
			if (value?.run_id !== runId) return null;
			if (value.type === 'run.completed') return usage;
			if (value.type === 'usage.updated') {
				const event = parseChatRunEvent(value);
				if (event.type === 'usage.updated') usage = event.payload;
			}
		}
		return null;
	},
	cancel: (runId: string, scope: ImageApiScope) => api.post(`/api/v1/chat/runs/${encodeURIComponent(runId)}/cancel`, {}, scope.token, scope.projectId, { experience: scope.experience }),
	upload: (file: File, scope: ImageApiScope, signal?: AbortSignal) => uploadChatAttachment(file, { ...scope, signal }),
	download: (assetId: string, scope: ImageApiScope, signal?: AbortSignal) => downloadChatAsset(assetId, { ...scope, signal })
};
