import { grantLumen, pendingLumen, refreshLumenAuth, setVerifiedLumenActor } from './lumenPermissionFixture';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { authReady, projectSwitching } from '$lib/stores/auth';
import type * as ImageStudioModule from '$lib/api/imageStudio';
import { ApiError } from '$lib/api/client';
import ImageStudio from '../ImageStudio.svelte';
import { IMAGE_STUDIO_STYLES, imageRequestAspectRatio } from '../imageStudioStyles';
import { estimateImageOutputTokens, imageInteger, validCustomImageSize } from '../imageStudioOptions';
import { t } from '$lib/i18n/ns/chat-studio';
import { initLocale } from '$lib/i18n/runtime.svelte';
import * as experience from '$lib/utils/experience';
import { tick } from 'svelte';
import { captureFlowExperience, type CapturedFlowExperience } from '$lib/stores/__tests__/experienceFlowHarness';

const api = vi.hoisted(() => ({
	models: vi.fn(), capabilities: vi.fn(), submit: vi.fn(), run: vi.fn(), usage: vi.fn(), cancel: vi.fn(), upload: vi.fn(), download: vi.fn(), gallery: vi.fn(), galleryAsset: vi.fn(), share: vi.fn()
}));
vi.mock('$lib/api/client', () => ({
	ApiError: class ApiError extends Error {
		constructor(public status: number, message: string) { super(message); }
	},
	api: { get: vi.fn() },
	fetchWithAuth: vi.fn()
}));
vi.mock('$lib/api/imageStudio', async (original) => ({
	...await original<typeof ImageStudioModule>(),
	imageStudioApi: api
}));
const ready = {
	id: 1, model_kind: 'image', model_name: 'image-model', display_name: 'Image Model', provider_api_key_configured: true,
	capabilities: { feature_gates: { image_output: { available: true, mode: 'native', pricing_available: true, reason_code: null } } }
};
const owner = {
	token: 'token', accessExpiresAt: null, userId: 'user-1', username: 'tester',
	projectId: 'project-1', projectName: 'Project 1', availableProjects: [], roles: [], isSystemAdmin: false, federated: false, domainId: 'domain-1', domainName: 'Domain', identityDomainId: 'domain-1', identityDomainName: 'Domain', isDomainManager: false
};

/** A result that arrives from the waiting dots, rather than one restored or replayed. */
const arrivedLive = (image: Element) => image.closest('[data-effect-live]')?.getAttribute('data-effect-live') === 'true';

/** The options live in the composer overlay; the docked bar only holds the prompt. */
async function openComposer() {
	const trigger = await screen.findByRole('button', { name: t('imageStudio.composer.open') });
	await waitFor(() => expect((trigger as HTMLButtonElement).disabled).toBe(false));
	await fireEvent.click(trigger);
}
async function openStudio(option: string = 'high') {
	await openComposer();
	return screen.findByRole('option', { name: option });
}
const showMine = () => fireEvent.click(screen.getByRole('tab', { name: t('imageStudio.gallery.mine') }));

function spanEvents(captured: CapturedFlowExperience, context: experience.ExperienceContext) {
	return captured.events.filter((event) => 'span_id' in event && event.span_id === context.spanId);
}

beforeEach(() => {
	vi.clearAllMocks();
	sessionStorage.clear();
	setVerifiedLumenActor(owner);
	api.models.mockResolvedValue([ready]);
	api.capabilities.mockResolvedValue({ available_image_variants: ['1024x1024:high', '1024x1024:medium'], max_image_count: 4 });
	api.submit.mockResolvedValue({ run_id: 'run-1', status: 'queued' });
	api.run.mockResolvedValue({ run_id: 'run-1', status: 'completed', terminal: true, output_assets: [{ asset_id: 'asset-1', size_bytes: 5, download_url: '/v1/assets/asset-1/download', mime_type: 'image/png' }] });
	api.usage.mockResolvedValue(null);
	api.cancel.mockResolvedValue({});
	api.upload.mockResolvedValue({ id: 'input-1', name: 'source.png', mime_type: 'image/png' });
	api.download.mockResolvedValue(new Blob(['image'], { type: 'image/png' }));
	api.gallery.mockResolvedValue({ items: [], next: null });
	api.galleryAsset.mockResolvedValue(new Blob(['image'], { type: 'image/png' }));
	const OriginalURL = URL;
	vi.stubGlobal('URL', Object.assign(class extends OriginalURL {}, {
		createObjectURL: vi.fn(() => 'blob:preview'), revokeObjectURL: vi.fn()
	}));
});
afterEach(() => { cleanup(); initLocale('ko'); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('Image Studio', () => {
	it('revalidates cached models and their last capabilities in parallel without blocking the draft', async () => {
		const cached = render(ImageStudio);
		await openStudio();
		cached.unmount();
		const freshModels = Promise.withResolvers<ImageStudioModule.ImageModel[]>();
		const freshOptions = Promise.withResolvers<ImageStudioModule.ImageCapabilities>();
		api.models.mockReturnValueOnce(freshModels.promise);
		api.capabilities.mockReturnValueOnce(freshOptions.promise);
		render(ImageStudio);
		await waitFor(() => expect(api.capabilities).toHaveBeenCalledTimes(2));
		await openStudio();
		expect(api.models.mock.calls[1][1]).toBe(false);
		expect(api.capabilities.mock.calls[1][2]).toBe(false);
		const example = screen.getByRole('button', { name: t('imageStudio.gallery.example.cat.label') });
		await fireEvent.click(example);
		await fireEvent.change(screen.getByRole('combobox', { name: t('imageStudio.qualityLabel') }), { target: { value: 'medium' } });
		const create = screen.getByRole('button', { name: t('imageStudio.createImage') });
		expect(create).toHaveProperty('disabled', false);
		freshModels.resolve([{ ...ready, provider_id: 1, provider_type: 'openai', provider_sort_order: 0, sort_order: 0, capabilities: { feature_gates: { image_output: { available: true, mode: 'native', pricing_available: true, reason_code: null } } } }]);
		freshOptions.resolve({ available_image_variants: ['1024x1024:high', '1024x1024:medium'], max_image_count: 4 });
		await tick();
		await fireEvent.click(create);
		expect(api.submit.mock.calls[0][1]).toMatchObject({ prompt: t('imageStudio.gallery.example.cat.prompt'), quality: 'medium' });
		expect(api.submit.mock.calls[0][1]).not.toHaveProperty('share');
	});

	it('opts in for one run without changing the next request', async () => {
		render(ImageStudio);
		await openStudio();
		const share = screen.getByRole('checkbox', { name: t('imageStudio.gallery.share') });
		expect(share).toHaveProperty('checked', false);
		await fireEvent.click(share);
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.gallery.example.cat.label') }));
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await screen.findByRole('img', { name: t('imageStudio.generatedImage') });
		expect(api.submit.mock.calls[0][1]).toMatchObject({ share: true });
		expect(share).toHaveProperty('checked', false);
	});

	it('continues the shared gallery cursor and keeps shared rows out of the owned tab', async () => {
		const item = (run_id: string, prompt: string, is_mine = false): ImageStudioModule.ImageGalleryItem => ({
			run_id, prompt, is_mine, shared: !is_mine, created_at: '2026-12-13T00:00:00Z', owner_name: is_mine ? 'Me' : 'Artist',
			model: { id: 1, name: 'model', display_name: 'Image Model' },
			options: { size: '1024x1024', quality: 'high', n: 1 },
			usage: { input_tokens: 25, output_tokens: 100, total_tokens: 125, credits: '0.01', cost_usd: '0.01' },
			images: [{ asset_id: `asset-${run_id}`, mime_type: 'image/png', width: 1536, height: 1024, url: '' }]
		});
		api.gallery.mockResolvedValueOnce({ items: [item('shared-1', 'A shared picture')], next: 'cursor-1' })
			.mockResolvedValueOnce({ items: [item('shared-2', 'A second shared picture')], next: null })
			.mockResolvedValueOnce({ items: [item('mine-1', 'My private picture', true)], next: null });
		render(ImageStudio);
		await screen.findByText('A shared picture');
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.gallery.loadMore') }));
		await screen.findByText('A second shared picture');
		expect(api.gallery).toHaveBeenLastCalledWith('shared', 'cursor-1', expect.objectContaining({ projectId: owner.projectId }), expect.any(AbortSignal));
		await fireEvent.click(screen.getByRole('tab', { name: t('imageStudio.gallery.mine') }));
		await screen.findByText('My private picture');
		expect(screen.queryByText('A shared picture')).toBeNull();
		expect(screen.queryByText('A second shared picture')).toBeNull();
		expect(screen.getByText(t('imageStudio.gallery.privateStatus'))).toBeTruthy();
		// Switching back shows the cached page without asking the server again.
		await fireEvent.click(screen.getByRole('tab', { name: t('imageStudio.gallery.shared') }));
		await screen.findByText('A second shared picture');
		expect(api.gallery).toHaveBeenCalledTimes(3);
		expect(screen.getByText('A shared picture').closest<HTMLElement>('.tile')!.getAttribute('data-ratio')).toBe('1.500');
	});

	it('shows the listed smaller copies and saves the full file', async () => {
		const image = { asset_id: 'asset-1', mime_type: 'image/png', width: 1536, height: 1024, url: '', thumbnail_url: '/thumb', preview_url: '/preview' };
		api.gallery.mockResolvedValue({ items: [{
			run_id: 'run-9', prompt: 'A listed picture', is_mine: false, shared: true, created_at: '2026-12-13T00:00:00Z', owner_name: 'Artist',
			model: { id: 1, name: 'model', display_name: 'Image Model' }, options: { size: '1024x1024', quality: 'high', n: 1 },
			usage: { input_tokens: 1, output_tokens: 1, total_tokens: 2, credits: '0.01', cost_usd: '0.01' }, images: [image]
		}], next: null });
		api.galleryAsset.mockImplementation(async (...call: unknown[]) => new Blob(['image'], { type: call[4] ? 'image/webp' : 'image/png' }));
		const saved: string[] = [];
		vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
		render(ImageStudio);
		const tile = (await screen.findByText('A listed picture')).closest<HTMLButtonElement>('.tile')!;
		await waitFor(() => expect(tile.querySelector('img')).toBeTruthy());
		expect(api.galleryAsset.mock.calls.map((call) => call[4])).toEqual(['thumb']);
		await fireEvent.click(tile);
		const viewer = document.querySelector<HTMLElement>('dialog.viewer')!;
		await waitFor(() => expect(viewer.querySelector('img')).toBeTruthy());
		expect(api.galleryAsset.mock.calls.map((call) => call[4])).toEqual(['thumb', 'preview']);
		// The preview on screen is not the file to keep: saving reads the full one.
		const button = [...viewer.querySelectorAll('button')].find((entry) => entry.textContent?.trim() === t('imageStudio.download'))!;
		expect(viewer.querySelector('a[download]')).toBeNull();
		await fireEvent.click(button);
		await waitFor(() => expect(saved).toEqual(['image-asset-1.png']));
		expect(api.galleryAsset.mock.calls.map((call) => call[4])).toEqual(['thumb', 'preview', undefined]);
	});

	it('reveals a new result from its preview copy', async () => {
		api.run.mockResolvedValue({ run_id: 'run-1', status: 'completed', terminal: true, output_assets: [{
			asset_id: 'asset-1', size_bytes: 5, download_url: '/v1/assets/asset-1/download', mime_type: 'image/png',
			width: 1536, height: 1024, thumbnail_url: '/thumb', preview_url: '/preview'
		}] });
		api.download.mockResolvedValue(new Blob(['image'], { type: 'image/webp' }));
		render(ImageStudio);
		await openStudio();
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.gallery.example.cat.label') }));
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await screen.findByRole('img', { name: t('imageStudio.generatedImage') });
		expect(api.download.mock.calls.map((call) => call[3])).toEqual(['preview']);
	});

	const limits = { min_pixels: 655360, max_pixels: 8294400, dimension_multiple: 16, max_edge: 3840, max_aspect_ratio: 3 };
	const openaiCapabilities = {
		available_image_variants: ['1024x1024:high', '1024x1024:xhigh', '1024x1024:max'], max_image_count: 10,
		image_custom_size: limits, image_output_price_per_million: '30',
		image_backgrounds: ['auto', 'opaque', 'transparent'], image_output_formats: ['png', 'jpeg', 'webp', 'gif', 'svg'],
		image_complexities: ['low', 'medium', 'high'],
		image_gif: { min_frame_count: 2, max_frame_count: 16, default_frame_count: 9, min_frame_duration_ms: 20, max_frame_duration_ms: 2000, default_frame_duration_ms: 200, max_total_pixels: 132710400 }
	};

	it.each([
		['1024x640', true], ['3840x2160', true], ['2880x2880', true], ['1025x1024', false],
		['3856x2160', false], ['3072x1008', false], ['2880x2896', false], ['1024x624', false], ['auto', false]
	] as const)('validates custom dimensions %s', (size, valid) => {
		expect(validCustomImageSize(size, limits)).toBe(valid);
	});

	it('preserves a blank numeric option without treating it as zero', () => {
		expect(imageInteger(null, 0, 100)).toBeUndefined();
		expect(imageInteger('', 0, 100)).toBeUndefined();
		expect(imageInteger(0, 0, 100)).toBe(0);
	});

	it('estimates output-only tokens with the published family-specific calculator', () => {
		expect(estimateImageOutputTokens('gpt-image-2.6-sunburst', '1024x1024', 'max', 2)).toBe(14048);
		expect(estimateImageOutputTokens('gpt-image-2.6-flare', '1024x1024', 'low', 1)).toBe(823);
		expect(estimateImageOutputTokens('gpt-image-2.5-flare', '1024x1536', 'xhigh', 1)).toBe(2459);
		expect(estimateImageOutputTokens('gpt-image-2.6-sunburst', '944x1536', 'high', 1)).toBe(1242);
		expect(estimateImageOutputTokens('gpt-image-2.6-sunburst', '784x2048', 'xhigh', 1)).toBe(1385);
		expect(estimateImageOutputTokens('gpt-image-2', '1024x1024', 'xhigh', 1)).toBeNull();
		expect(estimateImageOutputTokens('gpt-image-2', 'auto', 'high', 1)).toBeNull();
	});

	it('validates a custom size, submits matching advanced options, and displays provider usage', async () => {
		api.models.mockResolvedValue([{ ...ready, api_model_name: 'gpt-image-2.6-sunburst' }]);
		api.capabilities.mockResolvedValue(openaiCapabilities);
		api.usage.mockResolvedValue({ prompt_tokens: 123, completion_tokens: 7024, raw_cost: '0.211335', credited_cost: '0.24', components: [] });
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.xhigh'));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.size')), { target: { value: 'custom' } });
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'Forest' } });
		const custom = screen.getByRole('textbox', { name: t('imageStudio.options.custom') });
		await fireEvent.input(custom, { target: { value: '1025x1024' } });
		const create = screen.getByRole('button', { name: t('imageStudio.createImage') });
		await fireEvent.click(create);
		const help = t('imageStudio.options.sizeHelp', { multiple: '16', edge: '3,840', ratio: '3', min: '655,360', max: '8,294,400' });
		expect(await screen.findByText(t('imageStudio.options.badSize', { limits: help }))).toBeTruthy();
		expect(api.submit).not.toHaveBeenCalled();
		await fireEvent.input(custom, { target: { value: '1024X1024' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.qualityLabel')), { target: { value: 'max' } });
		expect(screen.getByText(/7024/).textContent).toContain('0.21072');
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.background')), { target: { value: 'transparent' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.format')), { target: { value: 'jpeg' } });
		expect(screen.queryByRole('option', { name: t('imageStudio.options.transparent') })).toBeNull();
		await fireEvent.input(screen.getByLabelText(t('imageStudio.options.compression')), { target: { value: '0' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.complexity')), { target: { value: 'high' } });
		await fireEvent.click(create);
		await waitFor(() => expect(api.submit.mock.calls[0]?.slice(0, 2)).toEqual(['generations', {
			model_id: '1', model_row_id: 1, prompt: 'Forest', size: '1024x1024', quality: 'max', n: 1, output_format: 'jpeg', output_compression: 0, complexity: 'high'
		}]));
		expect(await screen.findByText(/0.211335/)).toBeTruthy();
	});

	it('shows billed image units rather than token placeholders for a unit-priced completed run', async () => {
		initLocale('en');
		api.run.mockResolvedValue({
			run_id: 'run-1', status: 'completed', terminal: true,
			output_assets: ['asset-1', 'asset-2'].map((asset_id) => ({
				asset_id, mime_type: 'image/png', size_bytes: 5, download_url: `/v1/assets/${asset_id}/download`
			}))
		} satisfies ImageStudioModule.ImageRun);
		api.usage.mockResolvedValue({
			prompt_tokens: 0, completion_tokens: 0, raw_cost: '0.08', credited_cost: '0.1',
			components: [{ kind: 'image_units', quantity: '2', unit: 'image', unit_price_usd: '0.04', cost_usd: '0.08',
				segment_id: 'image', source: 'media', model_name: 'image-model', metadata: { size: '1024x1024', quality: 'high' } }]
		} satisfies ImageStudioModule.ImageUsage);
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'A tree' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.imageCount')), { target: { value: '2' } });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		expect(await screen.findByText(t('imageStudio.options.unitUsage', { count: '2', cost: '$0.08' }))).toBeTruthy();
		expect(screen.queryByText(/0 input tokens/)).toBeNull();
	});

	it.each(['gif', 'svg'] as const)('sends format-specific fields and displays %s only as an image', async (format) => {
		const mime = format === 'gif' ? 'image/gif' : 'image/svg+xml';
		api.capabilities.mockResolvedValue(openaiCapabilities);
		api.run.mockResolvedValue({ run_id: 'run-1', status: 'completed', terminal: true,
			output_assets: [{ asset_id: 'asset-1', size_bytes: 5, mime_type: mime }] });
		api.download.mockResolvedValue(new Blob(['fixture'], { type: mime }));
		const { container } = render(ImageStudio);
		await openStudio(format.toUpperCase());
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'Forest' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.imageCount')), { target: { value: '2' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.format')), { target: { value: format } });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await waitFor(() => expect(api.submit.mock.calls[0]?.[1]).toEqual({
			model_id: '1', model_row_id: 1, prompt: 'Forest', size: '1024x1024', quality: 'high', output_format: format,
			...(format === 'gif' ? { n: 2, frame_count: 9, frame_duration_ms: 200 } : { n: 1 })
		}));
		expect((await screen.findByRole('img', { name: t('imageStudio.generatedImage') })).getAttribute('src')).toBe('blob:preview');
		expect(container.querySelector('.image-frame svg, .image-frame object, .image-frame iframe')).toBeNull();
	});
	it('sends a selected SVG author and only one of its advertised reasoning efforts', async () => {
		api.capabilities.mockResolvedValue({
			...openaiCapabilities, image_svg_author_models: [{ model: 'gpt-6.2-sol', reasoning_efforts: ['low', 'high'] }]
		});
		render(ImageStudio);
		await openStudio('SVG');
		expect(screen.queryByLabelText(t('imageStudio.advanced.svgAuthor'))).toBeNull();
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.format')), { target: { value: 'svg' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.advanced.svgAuthor')), { target: { value: 'gpt-6.2-sol' } });
		await fireEvent.change(document.querySelector('#studio-svg-effort')!, { target: { value: 'high' } });
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'A tree' } });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await waitFor(() => expect(api.submit.mock.calls[0]?.[1]).toMatchObject({
			output_format: 'svg', svg_model: 'gpt-6.2-sol', svg_reasoning_effort: 'high', n: 1
		}));
	});

	it('formats advertised dimension limits in the current locale, including the Bengali aspect ratio', async () => {
		initLocale('bn');
		api.capabilities.mockResolvedValue(openaiCapabilities);
		render(ImageStudio);
		await openStudio(t('imageStudio.options.custom'));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.size')), { target: { value: 'custom' } });
		const note = await screen.findByText(/৩:১/);
		expect(note.textContent).toContain('৩,৮৪০');
		expect(note.textContent).toContain('৬,৫৫,৩৬০');
	});

	it('removes every pending batch attachment on abort and can submit with the completed source', async () => {
		api.capabilities.mockResolvedValue({ ...openaiCapabilities, max_image_input_count: 3 });
		const first = { id: 'ready-source', name: 'first.png' };
		const pending = Promise.withResolvers<{ id: string; name: string }>();
		api.upload.mockResolvedValueOnce(first).mockReturnValueOnce(pending.promise);
		vi.mocked(URL.createObjectURL)
			.mockReturnValueOnce('blob:first')
			.mockReturnValueOnce('blob:second')
			.mockReturnValueOnce('blob:third');
		render(ImageStudio);
		await openStudio('PNG');
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'A tree' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), {
			target: { files: ['first.png', 'second.png', 'third.png'].map((name) => new File(['pixels'], name, { type: 'image/png' })) }
		});
		await screen.findByText(t('imageStudio.uploadComplete', { name: first.name }));
		await waitFor(() => expect(api.upload).toHaveBeenCalledTimes(2));
		const signal = api.upload.mock.calls[1][2] as AbortSignal;
		const create = screen.getByRole('button', { name: t('imageStudio.createImage') });
		expect(create).toHaveProperty('disabled', true);
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.advanced.remove', { name: 'second.png' }) }));
		expect(signal.aborted).toBe(true);
		expect(screen.queryByText('second.png')).toBeNull();
		expect(screen.queryByText('third.png')).toBeNull();
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith('blob:first');
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:second');
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:third');
		pending.resolve({ id: 'discarded-source', name: 'second.png' });
		await tick();
		expect(api.upload).toHaveBeenCalledTimes(2);
		expect(create).toHaveProperty('disabled', false);
		await fireEvent.click(create);
		await waitFor(() => expect(api.submit.mock.calls[0]?.slice(0, 2)).toEqual([
			'edits', { model_id: '1', model_row_id: 1, prompt: 'A tree', size: '1024x1024', quality: 'high', n: 1, input_asset_id: 'ready-source' }
		]));
	});

	it('retains mask incompatibility and submits ordered sources with one replacement markup', async () => {
		api.capabilities.mockResolvedValue({
			...openaiCapabilities, available_image_variants: ['auto:high', ...openaiCapabilities.available_image_variants],
			image_gif: { ...openaiCapabilities.image_gif, size_auto_supported: false, max_total_pixels: 10_485_760 },
			max_image_input_count: 2, image_mask_supported: true, image_markup_supported: true,
			image_moderation_options: ['auto', 'low'], image_input_fidelities: ['low', 'high']
		});
		api.upload.mockImplementation(async (file: File) => ({ id: file.name, name: file.name }));
		const file = (name: string) => new File(['pixels'], name, { type: 'image/png' });
		render(ImageStudio);
		await openStudio('GIF');
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'A tree' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [file('first.png'), file('second.png')] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'second.png' }));
		expect(screen.queryByRole('option', { name: 'SVG' })).toBeNull();
		const overlay = screen.getByLabelText(t('imageStudio.advanced.overlayFile'));
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.advanced.mask') }));
		await fireEvent.change(overlay, { target: { files: [file('mask.png')] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'mask.png' }));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.options.format')), { target: { value: 'gif' } });
		expect(screen.getByLabelText(t('imageStudio.size'))).toHaveProperty('value', '1024x1024');
		expect(screen.queryByRole('option', { name: t('imageStudio.autoSize') })).toBeNull();
		expect(await screen.findByText(t('imageStudio.advanced.attachmentConflict'))).toBeTruthy();
		const create = screen.getByRole('button', { name: t('imageStudio.createImage') });
		expect(create).toHaveProperty('disabled', true);
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.advanced.markup') }));
		await fireEvent.change(overlay, { target: { files: [file('markup.png')] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'markup.png' }));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.advanced.moderation')), { target: { value: 'low' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.advanced.fidelity')), { target: { value: 'high' } });
		await fireEvent.click(create);
		await waitFor(() => expect(api.submit.mock.calls[0]?.[1]).toEqual({
			model_id: '1', model_row_id: 1, prompt: 'A tree', size: '1024x1024', quality: 'high', n: 1, output_format: 'gif',
			frame_count: 9, frame_duration_ms: 200, input_asset_ids: ['first.png', 'second.png'],
			markup_asset_id: 'markup.png', moderation: 'low', input_fidelity: 'high'
		}));
	});

	it.each(['models', 'capabilities'] as const)('commits the mounted %s error without serializing raw error or prompt', async (read) => {
		const pending = Promise.withResolvers<never>();
		api[read].mockReturnValueOnce(pending.promise);
		const captured = captureFlowExperience('/dashboard/chat/images', () => owner);
		const view = render(ImageStudio);
		try {
			await waitFor(() => expect(api[read]).toHaveBeenCalled());
			const context = (api[read].mock.calls[0][read === 'models' ? 0 : 1] as ImageStudioModule.ImageApiScope).experience!;
			await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'PRIVATE-IMAGE-PROMPT-CANARY' } });
			pending.reject(new ApiError(422, 'PRIVATE-IMAGE-READ-ERROR-CANARY'));
			await screen.findByText('PRIVATE-IMAGE-READ-ERROR-CANARY');
			await tick();
			await captured.flush();
			const events = spanEvents(captured, context);
			const step = read === 'models' ? 0 : 1;
			expect(events.map((event) => event.event_type)).toEqual(['view.state_changed', 'view.state_changed', 'result.applied', 'result.committed']);
			expect(events.map((event) => event.payload)).toEqual([{ state: 'loading', step }, { state: 'error', step }, { stage: 'state' }, { stage: 'dom' }]);
			expect(JSON.stringify(captured.events)).not.toMatch(/PRIVATE-IMAGE-(?:PROMPT|READ-ERROR)-CANARY/);
			expect(api[read]).toHaveBeenCalledTimes(1);
			expect(api.submit).not.toHaveBeenCalled();
			expect(api.upload).not.toHaveBeenCalled();
			expect(api.run).not.toHaveBeenCalled();
		} finally { view.unmount(); captured.collector.destroy(); }
	});

	describe.each(['models', 'capabilities'] as const)('%s error ownership', (read) => {
		it.each(['project', 'user', 'unmount'] as const)('ignores a failed response after %s', async (transition) => {
			const pending = Promise.withResolvers<never>();
			api[read].mockReturnValueOnce(pending.promise);
			// A fixed diagnostic owner isolates the Studio's own response fence.
			const captured = captureFlowExperience('/dashboard/chat/images', () => owner);
			const view = render(ImageStudio);
			try {
				await waitFor(() => expect(api[read]).toHaveBeenCalled());
				const context = (api[read].mock.calls[0][read === 'models' ? 0 : 1] as ImageStudioModule.ImageApiScope).experience!;
				if (transition === 'unmount') view.unmount();
				else {
					setVerifiedLumenActor(transition === 'project' ? { ...owner, projectId: 'project-2' } : { ...owner, userId: 'other-owner' });
					await tick();
				}
				pending.reject(new ApiError(422, 'PRIVATE-STALE-IMAGE-ERROR'));
				await tick();
				await tick();
				await captured.flush();
				expect(spanEvents(captured, context).map((event) => event.event_type)).toEqual(['view.state_changed']);
				expect(screen.queryByText('PRIVATE-STALE-IMAGE-ERROR')).toBeNull();
			} finally { if (transition !== 'unmount') view.unmount(); captured.collector.destroy(); }
		});

		it.each(['project', 'user', 'unmount'] as const)('does not commit an applied error when %s occurs before the DOM tick', async (transition) => {
			const pending = Promise.withResolvers<never>();
			api[read].mockReturnValueOnce(pending.promise);
			const captured = captureFlowExperience('/dashboard/chat/images', () => owner);
			const view = render(ImageStudio);
			let unmounted = false;
			const apply = experience.experienceApplied;
			try {
				await waitFor(() => expect(api[read]).toHaveBeenCalled());
				const context = (api[read].mock.calls[0][read === 'models' ? 0 : 1] as ImageStudioModule.ImageApiScope).experience!;
				vi.spyOn(experience, 'experienceApplied').mockImplementation((candidate, ...args) => {
					const result = apply(candidate, ...args);
					if (candidate === context) {
						if (transition === 'unmount') { view.unmount(); unmounted = true; }
						else setVerifiedLumenActor(transition === 'project' ? { ...owner, projectId: 'project-2' } : { ...owner, userId: 'other-owner' });
					}
					return result;
				});
				pending.reject(new ApiError(422, 'PRIVATE-APPLIED-IMAGE-ERROR'));
				await tick();
				await tick();
				await captured.flush();
				const events = spanEvents(captured, context);
				expect(events.map((event) => event.event_type)).toEqual(['view.state_changed', 'view.state_changed', 'result.applied', 'result.discarded']);
				expect(events.at(-1)?.payload).toEqual({ stage: 'dom', reason: 'stale' });
			} finally { if (!unmounted) view.unmount(); captured.collector.destroy(); }
		});
	});

	it('does not apply an obsolete capability error after selecting another image model', async () => {
		const pending = Promise.withResolvers<never>();
		api.models.mockResolvedValue([ready, { ...ready, id: 2, display_name: 'Other image model' }]);
		api.capabilities.mockReturnValueOnce(pending.promise);
		const captured = captureFlowExperience('/dashboard/chat/images', () => owner);
		const view = render(ImageStudio);
		try {
			await waitFor(() => expect(api.capabilities).toHaveBeenCalled());
			const context = (api.capabilities.mock.calls[0][1] as ImageStudioModule.ImageApiScope).experience!;
			await openComposer();
			await fireEvent.change(screen.getByRole('combobox', { name: t('imageStudio.model') }), { target: { value: '2' } });
			await screen.findByRole('option', { name: t('imageStudio.quality.high') });
			pending.reject(new ApiError(422, 'PRIVATE-OBSOLETE-IMAGE-ERROR'));
			await tick();
			await tick();
			await captured.flush();
			expect(spanEvents(captured, context).map((event) => event.event_type)).toEqual(['view.state_changed']);
			expect(screen.queryByText('PRIVATE-OBSOLETE-IMAGE-ERROR')).toBeNull();
		} finally { view.unmount(); captured.collector.destroy(); }
	});

	it('denies image generation to a chat-only user on the direct studio route', async () => {
		grantLumen('lumen-chat_user');
		render(ImageStudio);
		expect(screen.getByRole('button', { name: t('imageStudio.createImage') }).hasAttribute('disabled')).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		expect(api.submit).not.toHaveBeenCalled();
	});
	it.each(['', 'permission lookup failed'])('preserves input, output and selected options through same-actor refresh (%s)', async (permissionError) => {
		let sequence = 0;
		vi.mocked(URL.createObjectURL).mockImplementation(() => `blob:preserved-${++sequence}`);
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'Keep this composition' } });
		await fireEvent.change(screen.getByRole('combobox', { name: t('imageStudio.qualityLabel') }), { target: { value: 'medium' } });
		await fireEvent.change(screen.getByRole('combobox', { name: t('imageStudio.imageCount') }), { target: { value: '2' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'source.png' }));
		const input = screen.getByRole('img', { name: t('imageStudio.inputPreview') }).getAttribute('src');
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		const output = (await screen.findByRole('img', { name: t('imageStudio.generatedImage') })).getAttribute('src');
		pendingLumen(permissionError);
		refreshLumenAuth('refreshed-token');
		await waitFor(() => expect(screen.getByRole('button', { name: t('imageStudio.createImage') }).hasAttribute('disabled')).toBe(true));
		expect(screen.getByLabelText(t('imageStudio.inputImage')).hasAttribute('disabled')).toBe(true);
		expect(screen.getByRole('combobox', { name: t('imageStudio.size'), hidden: true }).hasAttribute('disabled')).toBe(true);
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
		expect(screen.queryByRole('img', { name: t('imageStudio.inputPreview') })).toBeNull();
		expect(URL.revokeObjectURL).not.toHaveBeenCalled();
		await fireEvent.submit(screen.getByRole('form', { name: t('imageStudio.request') }));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [new File(['other'], 'other.png', { type: 'image/png' })] } });
		expect(api.submit).toHaveBeenCalledTimes(1);
		expect(api.upload).toHaveBeenCalledTimes(1);
		grantLumen('lumen-images_user', 'lumen-assets_editor');
		expect((await screen.findByRole('img', { name: t('imageStudio.generatedImage') })).getAttribute('src')).toBe(output);
		expect(screen.getByRole('img', { name: t('imageStudio.inputPreview'), hidden: true }).getAttribute('src')).toBe(input);
		expect((screen.getByRole('textbox', { name: t('imageStudio.prompt') }) as HTMLTextAreaElement).value).toBe('Keep this composition');
		expect((screen.getByRole('combobox', { name: t('imageStudio.qualityLabel'), hidden: true }) as HTMLSelectElement).value).toBe('medium');
		expect((screen.getByRole('combobox', { name: t('imageStudio.imageCount'), hidden: true }) as HTMLSelectElement).value).toBe('2');
		expect(api.models).toHaveBeenCalledTimes(1);
		expect(api.capabilities).toHaveBeenCalledTimes(1);
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await waitFor(() => expect(api.submit).toHaveBeenLastCalledWith('edits', expect.objectContaining({ input_asset_id: 'input-1', quality: 'medium', n: 2 }), { token: 'refreshed-token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
	});

	it('keeps an upload alive through token refresh and publishes only after current assets permission returns', async () => {
		const upload = Promise.withResolvers<{ id: string; name: string }>();
		api.upload.mockReturnValueOnce(upload.promise);
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		const signal: AbortSignal = api.upload.mock.calls[0][2];
		pendingLumen();
		refreshLumenAuth('refreshed-token');
		await waitFor(() => expect(screen.getByLabelText(t('imageStudio.inputImage')).hasAttribute('disabled')).toBe(true));
		expect(signal.aborted).toBe(false);
		expect(URL.revokeObjectURL).not.toHaveBeenCalled();
		grantLumen('lumen-images_user', 'lumen-assets_editor');
		upload.resolve({ id: 'input-1', name: 'source.png' });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'source.png' }));
	});

	it('does not publish a response settled during pending permissions and retains its retry intent', async () => {
		const admission = Promise.withResolvers<{ run_id: string; status: string }>();
		api.submit.mockReturnValueOnce(admission.promise);
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'sunset' } });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		pendingLumen();
		admission.resolve({ run_id: 'unpublished-run', status: 'queued' });
		await admission.promise;
		await screen.findByRole('button', { name: t('imageStudio.createImage') });
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
		expect(sessionStorage.getItem('afterglow:image-studio:user-1:project-1')).toBeNull();
		grantLumen('lumen-images_user', 'lumen-assets_editor');
		await waitFor(() => expect(screen.getByRole('button', { name: t('imageStudio.createImage') }).hasAttribute('disabled')).toBe(false));
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
		expect((screen.getByRole('textbox', { name: t('imageStudio.prompt') }) as HTMLTextAreaElement).value).toBe('sunset');
		api.submit.mockResolvedValueOnce({ run_id: 'unpublished-run', status: 'queued' });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await screen.findByRole('img', { name: t('imageStudio.generatedImage') });
		expect(api.submit.mock.calls[1][3]).toBe(api.submit.mock.calls[0][3]);
		expect(sessionStorage.getItem('afterglow:image-studio:user-1:project-1')).toContain('unpublished-run');
	});

	it('pauses active run polling while pending and resumes with the refreshed token', async () => {
		api.run.mockResolvedValue({ run_id: 'run-1', status: 'running', terminal: false, output_assets: [] });
		const view = render(ImageStudio);
		try {
			await openStudio(t('imageStudio.quality.high'));
			await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'sunset' } });
			vi.useFakeTimers();
			await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
			await vi.advanceTimersByTimeAsync(0);
			expect(api.run).toHaveBeenCalledTimes(1);
			pendingLumen();
			refreshLumenAuth('refreshed-token');
			await vi.advanceTimersByTimeAsync(6000);
			expect(api.run).toHaveBeenCalledTimes(1);
			expect(screen.queryByLabelText(t('imageStudio.developing'))).toBeNull();
			grantLumen('lumen-images_user', 'lumen-assets_editor');
			await vi.advanceTimersByTimeAsync(0);
			expect(api.run).toHaveBeenLastCalledWith('run-1', { token: 'refreshed-token', projectId: 'project-1' });
			expect(screen.getByLabelText(t('imageStudio.developing'))).toBeTruthy();
		} finally { view.unmount(); vi.useRealTimers(); }
	});

	it('records run view transitions once while retaining every native polling request', async () => {
		api.run.mockResolvedValue({ run_id: 'run-1', status: 'running', terminal: false, output_assets: [] });
		const state = vi.spyOn(experience, 'experienceState');
		const view = render(ImageStudio);
		try {
			await openStudio(t('imageStudio.quality.high'));
			await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'private-prompt' } });
			vi.useFakeTimers();
			await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
			await vi.advanceTimersByTimeAsync(0);
			expect(state.mock.calls.filter(([, , step]) => step === 3)).toHaveLength(1);
			await vi.advanceTimersByTimeAsync(6000);
			expect(api.run.mock.calls.length).toBeGreaterThanOrEqual(4);
			expect(state.mock.calls.filter(([, , step]) => step === 3)).toHaveLength(1);
			api.run.mockResolvedValue({ run_id: 'run-1', status: 'failed', terminal: true, output_assets: [] });
			await vi.advanceTimersByTimeAsync(2000);
			expect(state.mock.calls.filter(([, , step]) => step === 3).map(([, value]) => value)).toEqual(['loading', 'error']);
		} finally { view.unmount(); vi.useRealTimers(); state.mockRestore(); }
	});

	it.each(['project', 'user', 'logout', 'switching'] as const)('clears input and output on actual %s transition', async (transition) => {
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'sunset' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'source.png' }));
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await screen.findByRole('img', { name: t('imageStudio.generatedImage') });
		if (transition === 'project') setVerifiedLumenActor({ ...owner, projectId: 'project-2' });
		else if (transition === 'user') setVerifiedLumenActor({ ...owner, userId: 'another-user' });
		else if (transition === 'logout') authReady.set(false);
		else projectSwitching.set(true);
		// The input preview, the result preview and its cached copy for the viewer and gallery.
		await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledTimes(3));
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
		expect(screen.queryByRole('img', { name: t('imageStudio.inputPreview') })).toBeNull();
		expect(screen.queryByRole('button', { name: /run-1/ })).toBeNull();
	});

	it.each(['lumen-images_user', 'lumen-assets_editor'])('releases only the state owned by the definitively revoked %s leaf', async (revoked) => {
		let sequence = 0;
		vi.mocked(URL.createObjectURL).mockImplementation(() => `blob:revocation-${++sequence}`);
		render(ImageStudio);
		await openStudio(t('imageStudio.quality.high'));
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'sunset' } });
		await fireEvent.change(screen.getByLabelText(t('imageStudio.inputImage')), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText(t('imageStudio.uploadComplete', { name: 'source.png' }));
		const input = screen.getByRole('img', { name: t('imageStudio.inputPreview') }).getAttribute('src');
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		const output = (await screen.findByRole('img', { name: t('imageStudio.generatedImage') })).getAttribute('src');
		if (revoked === 'lumen-images_user') {
			grantLumen('lumen-assets_editor');
			await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(output));
			expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(input);
			expect(screen.getByRole('img', { name: t('imageStudio.inputPreview'), hidden: true })).toBeTruthy();
			expect(screen.getByRole('button', { name: t('imageStudio.replaceImage'), hidden: true }).hasAttribute('disabled')).toBe(false);
		} else {
			grantLumen('lumen-images_user');
			await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(input));
			expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(output);
			expect(screen.getByRole('img', { name: t('imageStudio.generatedImage') })).toBeTruthy();
			expect(screen.getByLabelText(t('imageStudio.inputImage')).hasAttribute('disabled')).toBe(true);
		}
	});
	it.each(['en', 'ja', 'zh-CN'] as const)('translates style controls in %s without changing the provider prompt or retry intent', async (locale) => {
		api.submit.mockRejectedValue(new Error('lost response'));
		const style = IMAGE_STUDIO_STYLES.find((candidate) => candidate.id === 'cinematic')!;
		render(ImageStudio);
		await openStudio('Image Model');
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'My unchanged draft' } });
		await fireEvent.click(screen.getByRole('button', { name: t(style.labelKey) }));
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(1));
		await waitFor(() => expect((screen.getByRole('button', { name: t('imageStudio.createImage') }) as HTMLButtonElement).disabled).toBe(false));
		const first = api.submit.mock.calls[0];
		initLocale(locale);
		const translatedStyle = await screen.findByRole('button', { name: t(style.labelKey) });
		expect(translatedStyle.getAttribute('aria-pressed')).toBe('true');
		expect(document.getElementById('studio-style-note')?.textContent).toContain(first[1].prompt.slice('My unchanged draft\n\n'.length));
		expect((screen.getByRole('textbox', { name: t('imageStudio.prompt') }) as HTMLTextAreaElement).value).toBe('My unchanged draft');
		expect((screen.getByRole('combobox', { name: t('imageStudio.qualityLabel') }) as HTMLSelectElement).value).toBe('high');
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(2));
		expect(api.submit.mock.calls[1][1]).toEqual({ model_id: '1', model_row_id: 1, style: style.id, prompt: `My unchanged draft\n\n스타일: ${style.instruction}`, size: '1024x1024', quality: 'high', n: 1 });
		expect(api.submit.mock.calls[1][3]).toBe(first[3]);
	});

	it('updates local elapsed time and does not replay completion on a pending status poll', async () => {
		api.run.mockResolvedValue({ run_id: 'run-1', status: 'waiting_resource', terminal: false, output_assets: [] });
		const view = render(ImageStudio);
		try {
			await openStudio(t('imageStudio.quality.high'));
			await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'orange dusk' } });
			vi.useFakeTimers();
			vi.setSystemTime(new Date('2026-01-01T00:00:00Z'));
			await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
			await vi.advanceTimersByTimeAsync(0);
			const developing = screen.getByLabelText(t('imageStudio.developing'));
			expect(developing.textContent).toContain(t('imageStudio.status.waitingResource'));
			await vi.advanceTimersByTimeAsync(3000);
			expect(developing.textContent).toContain(t('imageStudio.elapsedSinceRequest', { seconds: 3 }));
			expect(screen.getByLabelText(t('imageStudio.developing'))).toBe(developing);
			// Cancellation can race completion; the resulting status read is still a live completion.
			api.run.mockResolvedValue({ run_id: 'run-1', status: 'completed', terminal: true, output_assets: [{ asset_id: 'asset-1', mime_type: 'image/png', size_bytes: 5, download_url: '/asset-1' }] });
			await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.cancelJob') }));
			await vi.advanceTimersByTimeAsync(0);
			const image = screen.getByRole('img', { name: t('imageStudio.generatedImage') });
			expect(arrivedLive(image)).toBe(true);
			await vi.advanceTimersByTimeAsync(1000);
			expect(api.run).toHaveBeenCalledTimes(4);
			expect(screen.getByRole('img', { name: t('imageStudio.generatedImage') })).toBe(image);
			expect(api.download).toHaveBeenCalledTimes(1);
		} finally {
			view.unmount();
			vi.useRealTimers();
		}
	});

	it('blocks submission when image route or pricing is unavailable even if a model is listed', async () => {
		api.models.mockResolvedValue([{ ...ready, capabilities: { feature_gates: { image_output: { available: false, mode: 'none', pricing_available: false, reason_code: 'route_unavailable' } } } }]);
		render(ImageStudio);
		await screen.findByText(t('mediaReadiness.route'));
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(true);
		expect(api.submit).not.toHaveBeenCalled();
	});

	it('rejects an unpriced model variant and never submits a guessed default', async () => {
		api.capabilities.mockResolvedValue({ available_image_variants: [], max_image_count: 0 });
		render(ImageStudio);
		await screen.findByText('선택한 모델의 가격이 설정된 이미지 크기·품질을 사용할 수 없습니다.');
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(true);
		expect(api.submit).not.toHaveBeenCalled();
	});

	it('explains an empty image model catalog and keeps submission disabled', async () => {
		api.models.mockResolvedValue([]);
		render(ImageStudio);
		await screen.findByText('사용 가능한 이미지 모델 없음');
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(true);
		expect(api.capabilities).not.toHaveBeenCalled();
	});

	it('submits a ready generation, displays owned output and restores it from local history', async () => {
		const mounted = render(ImageStudio);
		await openStudio('Image Model');
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledWith('generations', expect.objectContaining({ model_id: '1', prompt: 'orange dusk', size: '1024x1024', quality: 'high', n: 1 }), { token: 'token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
		const liveImage = await screen.findByRole('img', { name: '생성된 이미지' });
		expect(arrivedLive(liveImage)).toBe(true);
		expect(api.download).toHaveBeenCalledWith('asset-1', { token: 'token', projectId: 'project-1' }, expect.anything(), undefined);
		mounted.unmount();
		render(ImageStudio);
		await showMine();
		const historicalImage = await screen.findByRole('img', { name: '생성된 이미지' });
		expect(arrivedLive(historicalImage)).toBe(false);
		expect(api.run).toHaveBeenCalledWith('run-1', { token: 'token', projectId: 'project-1' });
	});

	it('does not animate an already completed admission replay', async () => {
		api.submit.mockResolvedValueOnce({ run_id: 'run-1', status: 'completed' });
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		const replayedImage = await screen.findByRole('img', { name: '생성된 이미지' });
		expect(arrivedLive(replayedImage)).toBe(false);
	});

	it('does not replay the live entrance when the same result is selected from history', async () => {
		sessionStorage.setItem('afterglow:image-studio:user-1:project-1', JSON.stringify(['run-2']));
		api.run.mockImplementation(async (id: string) => ({ run_id: id, status: 'completed', terminal: true, output_assets: [{ asset_id: `asset-of-${id}`, size_bytes: 5, download_url: '', mime_type: 'image/png' }] }));
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'orange dusk' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await screen.findByRole('img', { name: '생성된 이미지' });
		// Another job of this browser takes the front; the first one stays selectable as a tile.
		await fireEvent.click(screen.getByRole('button', { name: /run-2/ }));
		await fireEvent.click(await screen.findByRole('button', { name: /run-1/ }));
		const selectedImage = await screen.findByRole('img', { name: '생성된 이미지' });
		expect(arrivedLive(selectedImage)).toBe(false);
	});

	it('uploads input without a mode choice and isolates input and history across projects', async () => {
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'make it warmer' } });
		await fireEvent.change(screen.getByLabelText('입력 이미지'), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText('업로드 완료: source.png');
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledWith('edits', expect.objectContaining({ model_id: '1', input_asset_id: 'input-1' }), { token: 'token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
		await screen.findByRole('img', { name: '생성된 이미지' });
		setVerifiedLumenActor({ ...owner, projectId: 'project-2' });
		await waitFor(() => expect(screen.queryByRole('img', { name: '생성된 이미지' })).toBeNull());
		expect(screen.queryByRole('button', { name: /run-1/ })).toBeNull();
		expect(screen.queryByRole('img', { name: '입력 이미지 미리보기' })).toBeNull();
		await waitFor(() => expect(api.models).toHaveBeenLastCalledWith({ token: 'token', projectId: 'project-2' }, false));
		await waitFor(() => expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(false));
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenLastCalledWith('generations', expect.not.objectContaining({ input_asset_id: expect.anything() }), { token: 'token', projectId: 'project-2' }, expect.any(String), expect.any(AbortSignal)));
	});

	it('appends the visible style instruction to the submitted prompt and starts a new intent when the style changes or clears', async () => {
		const cinematic = IMAGE_STUDIO_STYLES.find((style) => style.id === 'cinematic')!;
		const pixel = IMAGE_STUDIO_STYLES.find((style) => style.id === 'pixel-art')!;
		api.submit.mockRejectedValueOnce(new Error('lost')).mockRejectedValueOnce(new Error('lost')).mockRejectedValueOnce(new Error('lost'));
		render(ImageStudio);
		await openStudio();
		const promptBox = screen.getByRole('textbox', { name: /프롬프트/ }) as HTMLTextAreaElement;
		await fireEvent.input(promptBox, { target: { value: 'orange dusk' } });
		await fireEvent.click(screen.getByRole('button', { name: t(cinematic.labelKey) }));
		expect(screen.getByRole('button', { name: t(cinematic.labelKey) }).getAttribute('aria-pressed')).toBe('true');
		expect(promptBox.value).toBe('orange dusk');
		expect(screen.getByText(new RegExp(cinematic.instruction))).toBeTruthy();
		const submitButton = () => screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement;
		await fireEvent.click(submitButton());
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(1));
		expect(api.submit.mock.calls[0][1]).toEqual(expect.objectContaining({ prompt: `orange dusk\n\n스타일: ${cinematic.instruction}` }));
		expect(api.submit.mock.calls[0][1].style).toBe(cinematic.id);
		await waitFor(() => expect(submitButton().disabled).toBe(false));
		await fireEvent.click(screen.getByRole('button', { name: t(pixel.labelKey) }));
		expect(screen.getByRole('button', { name: t(cinematic.labelKey) }).getAttribute('aria-pressed')).toBe('false');
		await fireEvent.click(submitButton());
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(2));
		expect(api.submit.mock.calls[1][1].prompt).toBe(`orange dusk\n\n스타일: ${pixel.instruction}`);
		expect(api.submit.mock.calls[1][3]).not.toBe(api.submit.mock.calls[0][3]);
		await waitFor(() => expect(submitButton().disabled).toBe(false));
		await fireEvent.click(screen.getByRole('button', { name: '스타일 지우기' }));
		expect(promptBox.value).toBe('orange dusk');
		await fireEvent.click(submitButton());
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(3));
		expect(api.submit.mock.calls[2][1].prompt).toBe('orange dusk');
		expect(new Set(api.submit.mock.calls.map((call) => call[3])).size).toBe(3);
	});

	it('previews the attached input and revokes it on replace, removal and unmount', async () => {
		let created = 0;
		vi.mocked(URL.createObjectURL).mockImplementation(() => `blob:input-${++created}`);
		api.upload.mockImplementation(async (file: File) => ({ id: `asset-${file.name}`, name: file.name, mime_type: 'image/png' }));
		const mounted = render(ImageStudio);
		await openStudio('Image Model');
		const fileInput = screen.getByLabelText('입력 이미지');
		await fireEvent.change(fileInput, { target: { files: [new File(['a'], 'first.png', { type: 'image/png' })] } });
		expect((await screen.findByRole('img', { name: '입력 이미지 미리보기' })).getAttribute('src')).toBe('blob:input-1');
		await screen.findByText('업로드 완료: first.png');
		await fireEvent.change(fileInput, { target: { files: [new File(['b'], 'second.png', { type: 'image/png' })] } });
		await screen.findByText('업로드 완료: second.png');
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:input-1');
		expect(screen.getByRole('img', { name: '입력 이미지 미리보기' }).getAttribute('src')).toBe('blob:input-2');
		await fireEvent.click(screen.getByRole('button', { name: '첨부 이미지 제거' }));
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:input-2');
		expect(screen.queryByRole('img', { name: '입력 이미지 미리보기' })).toBeNull();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'warmer' } });
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(false);
		await fireEvent.change(fileInput, { target: { files: [new File(['c'], 'third.png', { type: 'image/png' })] } });
		await screen.findByText('업로드 완료: third.png');
		mounted.unmount();
		expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:input-3');
	});

	it('keeps an in-flight canonical input when a history run is selected during upload', async () => {
		sessionStorage.setItem('afterglow:image-studio:user-1:project-1', JSON.stringify(['run-1', 'run-2']));
		const upload = Promise.withResolvers<{ id: string; name: string; mime_type: string }>();
		api.upload.mockReturnValueOnce(upload.promise);
		render(ImageStudio);
		await openStudio();
		await fireEvent.change(screen.getByLabelText('입력 이미지'), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText('입력 이미지를 업로드하는 중…');
		await showMine();
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === '입력 이미지를 업로드하는 중…')).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: /run-2/ }));
		await waitFor(() => expect(api.run).toHaveBeenCalledWith('run-2', { token: 'token', projectId: 'project-1' }));
		upload.resolve({ id: 'input-1', name: 'source.png', mime_type: 'image/png' });
		await screen.findByText('업로드 완료: source.png');
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'make it warmer' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledWith('edits', expect.objectContaining({ input_asset_id: 'input-1', prompt: 'make it warmer' }), { token: 'token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
	});

	it('resets quantity and submits the exact same-name model row selected across provider groups', async () => {
		api.models.mockResolvedValue([{ ...ready, provider_id: 1, provider: 'OpenAI' }, { ...ready, id: 2, provider_id: 2, provider: 'Gemini' }]);
		api.capabilities.mockImplementation(async (id: number) => ({ available_image_variants: ['1024x1024:high'], max_image_count: id === 2 ? 1 : 4 }));
		render(ImageStudio);
		await openStudio('3');
		await fireEvent.change(screen.getByRole('combobox', { name: '이미지 수' }), { target: { value: '3' } });
		await fireEvent.input(screen.getByLabelText(t('imageStudio.prompt')), { target: { value: 'Forest' } });
		const create = screen.getByRole('button', { name: t('imageStudio.createImage') });
		await fireEvent.change(screen.getByRole('combobox', { name: '이미지 모델' }), { target: { value: '2' } });
		await waitFor(() => expect((screen.getByRole('combobox', { name: '이미지 수' }) as HTMLSelectElement).value).toBe('1'));
		expect(screen.queryByRole('option', { name: '3' })).toBeNull();
		await waitFor(() => expect(create).toHaveProperty('disabled', false));
		await fireEvent.click(create);
		expect(api.submit).toHaveBeenCalledWith('generations', {
			model_id: '2', model_row_id: 2, prompt: 'Forest', size: '1024x1024', quality: 'high', n: 1
		}, expect.anything(), expect.any(String), expect.any(AbortSignal));
	});

	it('reuses an intent key after a lost response but changes it when the draft changes', async () => {
		api.submit.mockRejectedValueOnce(new Error('response lost')).mockRejectedValueOnce(new Error('response lost'));
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'sunrise' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(1));
		await waitFor(() => expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(false));
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(2));
		expect(api.submit.mock.calls[1][3]).toBe(api.submit.mock.calls[0][3]);
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'sunset' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await waitFor(() => expect(api.submit).toHaveBeenCalledTimes(3));
		expect(api.submit.mock.calls[2][3]).not.toBe(api.submit.mock.calls[0][3]);
	});

	it('keeps a reference-generation input after a provider rejection and changes intent when the image is removed', async () => {
		api.submit.mockRejectedValueOnce(new ApiError(422, 'image input token price is unavailable'));
		render(ImageStudio);
		await openStudio();
		await fireEvent.change(screen.getByLabelText('입력 이미지'), { target: { files: [new File(['pixels'], 'reference.png', { type: 'image/png' })] } });
		await screen.findByText('업로드 완료: source.png');
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: '이 캐릭터를 참고해서 새로운 우주 배경의 포스터를 그려줘.' } });
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await screen.findByText('image input token price is unavailable');
		expect(api.submit).toHaveBeenCalledTimes(1);
		expect(api.submit.mock.calls[0][0]).toBe('edits');
		expect(api.submit.mock.calls[0][1].input_asset_id).toBe('input-1');
		expect(screen.getByRole('img', { name: '입력 이미지 미리보기' })).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: '첨부 이미지 제거' }));
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await screen.findByRole('img', { name: '생성된 이미지' });
		expect(api.submit).toHaveBeenCalledTimes(2);
		expect(api.submit.mock.calls[1][0]).toBe('generations');
		expect(api.submit.mock.calls[1][1]).not.toHaveProperty('input_asset_id');
		expect(api.submit.mock.calls[1][3]).not.toBe(api.submit.mock.calls[0][3]);
	});

	it('blocks submission during upload and ignores its late success after input removal', async () => {
		const upload = Promise.withResolvers<{ id: string; name: string; mime_type: string }>();
		api.upload.mockReturnValueOnce(upload.promise);
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: '새로운 풍경을 그려줘.' } });
		await fireEvent.change(screen.getByLabelText('입력 이미지'), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText('입력 이미지를 업로드하는 중…');
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(true);
		await fireEvent.submit(screen.getByRole('form', { name: '이미지 요청' }));
		expect(api.submit).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: '첨부 이미지 제거' }));
		expect(api.upload.mock.calls[0][2].aborted).toBe(true);
		upload.resolve({ id: 'obsolete-input', name: 'source.png', mime_type: 'image/png' });
		await upload.promise;
		expect(screen.queryByRole('img', { name: '입력 이미지 미리보기' })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await screen.findByRole('img', { name: '생성된 이미지' });
		expect(api.submit).toHaveBeenCalledTimes(1);
		expect(api.submit.mock.calls[0][0]).toBe('generations');
		expect(api.submit.mock.calls[0][1]).not.toHaveProperty('input_asset_id');
	});

	it('retains a failed upload and requires explicit removal before a text-only request', async () => {
		api.upload.mockRejectedValueOnce(new Error('upload unavailable'));
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: '첨부 이미지의 배경만 바꿔줘.' } });
		await fireEvent.change(screen.getByLabelText('입력 이미지'), { target: { files: [new File(['pixels'], 'source.png', { type: 'image/png' })] } });
		await screen.findByText(/입력 이미지 업로드 실패/);
		expect(screen.getByRole('img', { name: '입력 이미지 미리보기' })).toBeTruthy();
		expect((screen.getByRole('button', { name: '이미지 만들기' }) as HTMLButtonElement).disabled).toBe(true);
		await fireEvent.submit(screen.getByRole('form', { name: '이미지 요청' }));
		expect(api.submit).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: '첨부 이미지 제거' }));
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		await screen.findByRole('img', { name: '생성된 이미지' });
		expect(api.submit).toHaveBeenCalledTimes(1);
		expect(api.submit.mock.calls[0][0]).toBe('generations');
		expect(api.submit.mock.calls[0][1]).not.toHaveProperty('input_asset_id');
	});

	it('cancels an active run and reports the terminal cancellation', async () => {
		api.capabilities.mockResolvedValueOnce({ available_image_variants: ['1536x1024:high'], max_image_count: 1 });
		let canceled = false;
		api.run.mockImplementation(async () => ({ run_id: 'run-1', status: canceled ? 'canceled' : 'running', terminal: canceled, output_assets: [] }));
		api.cancel.mockImplementation(async () => { canceled = true; return {}; });
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: /프롬프트/ }), { target: { value: 'cloud' } });
		await waitFor(() => expect(screen.getByRole('button', { name: t('imageStudio.createImage') }).hasAttribute('disabled')).toBe(false));
		await fireEvent.click(screen.getByRole('button', { name: '이미지 만들기' }));
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
		const developing = await screen.findByLabelText(t('imageStudio.developing'));
		expect(within(developing).getByText(t('imageStudio.developing')).getAttribute('aria-busy')).toBe('true');
		expect(Number.parseFloat(developing.querySelector<HTMLElement>('.stage')!.style.aspectRatio)).toBeCloseTo(1.5);
		const status = within(developing).getByRole('status');
		expect(status).toBeTruthy();
		expect(status.closest('[aria-busy="true"]')).toBeNull();
		await fireEvent.click(await screen.findByRole('button', { name: '작업 취소' }));
		await screen.findByText('작업이 취소되었습니다.');
		expect(api.cancel).toHaveBeenCalledWith('run-1', { token: 'token', projectId: 'project-1' });
		expect(screen.queryByLabelText(t('imageStudio.developing'))).toBeNull();
		expect(screen.queryByRole('img', { name: t('imageStudio.generatedImage') })).toBeNull();
	});
});

describe('Image Studio composer', () => {
	it('centers the same input when typing starts, and Escape keeps the draft', async () => {
		render(ImageStudio);
		const box = screen.getByRole('textbox', { name: t('imageStudio.prompt') }) as HTMLTextAreaElement;
		await waitFor(() => expect(box.disabled).toBe(false));
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(screen.queryByRole('combobox', { name: t('imageStudio.model') })).toBeNull();
		box.focus();
		await fireEvent.input(box, { target: { value: '달빛' } });
		const dialog = await screen.findByRole('dialog', { name: t('imageStudio.newImage') });
		// The node is not replaced: focus and an IME composition survive the move.
		expect(within(dialog).getByRole('textbox', { name: t('imageStudio.prompt') })).toBe(box);
		expect(document.activeElement).toBe(box);
		expect(within(dialog).getByRole('combobox', { name: t('imageStudio.model') })).toBeTruthy();
		await fireEvent.keyDown(box, { key: 'Escape' });
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		expect(box.value).toBe('달빛');
		expect(document.activeElement).toBe(box);
		expect(api.submit).not.toHaveBeenCalled();
	});

	it('closes after an accepted request and stays open with the reason after a rejected one', async () => {
		api.submit.mockRejectedValueOnce(new ApiError(422, 'bad size'));
		render(ImageStudio);
		await openStudio();
		await fireEvent.input(screen.getByRole('textbox', { name: t('imageStudio.prompt') }), { target: { value: 'harbor' } });
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		expect((await screen.findByRole('alert')).textContent).toContain('bad size');
		expect(screen.getByRole('dialog')).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.createImage') }));
		await screen.findByRole('img', { name: t('imageStudio.generatedImage') });
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(screen.getByRole('tab', { name: t('imageStudio.gallery.mine') }).getAttribute('aria-selected')).toBe('true');
	});

	it('shows earlier failed jobs of this browser as tiles that can be removed from the list', async () => {
		sessionStorage.setItem('afterglow:image-studio:user-1:project-1', JSON.stringify(['run-1', 'run-old']));
		api.run.mockImplementation(async (id: string) => ({ run_id: id, status: id === 'run-old' ? 'failed' : 'completed', terminal: true, output_assets: [] }));
		render(ImageStudio);
		await showMine();
		const tile = await screen.findByRole('button', { name: new RegExp(`run-old.*${t('imageStudio.status.failed')}`) });
		expect(tile).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: t('imageStudio.gallery.dismissJob') }));
		expect(screen.queryByRole('button', { name: /run-old/ })).toBeNull();
		expect(sessionStorage.getItem('afterglow:image-studio:user-1:project-1')).toBe(JSON.stringify(['run-1']));
	});
});

describe('image developing aspect ratio', () => {
	it('uses requested dimensions without pretending an automatic or unknown size is square', () => {
		expect(imageRequestAspectRatio('1536x1024')).toBe('1536 / 1024');
		expect(imageRequestAspectRatio('1024x1536')).toBe('1024 / 1536');
		expect(imageRequestAspectRatio('auto')).toBeNull();
		expect(imageRequestAspectRatio(null)).toBeNull();
		expect(imageRequestAspectRatio('0x1024')).toBeNull();
	});
});
