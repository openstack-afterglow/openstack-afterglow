<script lang="ts">
	import { onDestroy, tick, untrack } from 'svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { imageRendition, imageStudioApi, imageModelReadiness, type ImageEditFields, type ImageModel, type ImageRun, type ImageUsage, type ImageApiScope, type ImageCapabilities } from '$lib/api/imageStudio';
	import { isChatImageMime } from '$lib/api/chatAttachments';
	import { ApiError } from '$lib/api/client';
	import { Alert, Button, Field, SelectInput, TextareaInput, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { IMAGE_STUDIO_STYLES, composeImagePrompt, imageRequestAspectRatio, type ImageStudioStyleId } from './imageStudioStyles';
	import { estimateImageOutputTokens, imageAssetExtension, imageDimensions, imageInteger, validCustomImageSize } from './imageStudioOptions';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { effortLabel } from '$lib/api/chatEffort';
	import { t as chatT } from '$lib/i18n/ns/chat-panel';
	import { t as commonT } from '$lib/i18n/ns/common';
	import { serviceCapabilities, serviceDenials } from '$lib/stores/servicePermissions';
	import LumenPermissionNotice from './LumenPermissionNotice.svelte';
	import PersonalWorkspaceNotice from './PersonalWorkspaceNotice.svelte';
	import { personalWorkspace } from '$lib/stores/personalWorkspace';
	import { dashboardCreditMessage } from '$lib/api/chatDomainBilling';
	import { groupModelProviders } from '$lib/api/modelCatalog';
	import { modelBillingReason } from '$lib/api/modelDomainBilling';
	import ImageGallery, { type ViewerTarget } from './ImageGallery.svelte';
	import LazyImage from './LazyImage.svelte';
	import { createImageCache } from './imageCache';
	import { rememberImageRatio, tileRatio } from './galleryLayout';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import type { ImageGalleryView, ImageOutputAsset, ImageVariant } from '$lib/api/imageStudio';
	import ImageEffectBox from './ImageEffectBox.svelte';
	import { batchDelay } from '$lib/imageEffect/config';
	import { prefersReducedMotion } from '$lib/utils/motion';
	import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState } from '$lib/utils/experience';

	// The actor survives token/permission refresh; each action checks its own leaf.
	const scope = $derived($authReady && !$projectSwitching && $auth.token && $auth.projectId && $auth.userId ? { token: $auth.token, projectId: $auth.projectId } : null);
	const imagesAllowed = $derived(Boolean(scope) && $serviceCapabilities('lumen-images_user'));
	const assetsAllowed = $derived(Boolean(scope) && $serviceCapabilities('lumen-assets_editor'));
	const storageKey = $derived(`afterglow:image-studio:${$auth.userId ?? ''}:${$auth.projectId ?? ''}`);
	const preferenceKey = $derived(`${storageKey}:options-v1`);
	const uid = $props.id();
	let advanced = $state<HTMLDetailsElement>();
	let shareOnComplete = $state(false);
	let galleryRevision = $state(0);
	// One cache for the page: tabs, the viewer and restored jobs share its object URLs.
	const imageCache = createImageCache();
	let galleryView = $state<ImageGalleryView>('shared');
	let mineRunIds = $state<string[] | null>(null);
	/** Earlier jobs of this browser that the gallery does not list. */
	let historyRuns = $state<Record<string, ImageRun>>({});
	const historyRequested = new Set<string>();
	let measuredRatios = $state<Record<string, number>>({});
	/** The same composer node is docked or centered, so focus and IME composition survive. */
	let expanded = $state(false);
	const examples = ['cat', 'coast', 'city'] as const;
	interface CachedOptions {
		models?: ImageModel[];
		last?: { id: number; capabilities: ImageCapabilities };
	}
	let cachedOptions: CachedOptions = {};
	let models = $state<ImageModel[]>([]);
	let modelId = $state<number | null>(null);
	let modelsLoading = $state(false);
	let modelsLoaded = $state(false);
	let modelsError = $state('');
	let capabilities = $state<ImageCapabilities | null>(null);
	let capabilitiesLoading = $state(false);
	let capabilitiesError = $state('');
	let capabilityRequest = 0;
	let prompt = $state('');
	let styleId = $state<ImageStudioStyleId | null>(null);
	let size = $state('1024x1024');
	let quality = $state('high');
	let count = $state('1');
	let customSize = $state('');
	let customSizeField = $state<HTMLInputElement | null>(null);
	let customSizeChecked = $state(false);
	let background = $state('');
	let outputFormat = $state('');
	let compression = $state('');
	let complexity = $state('');
	let frameCount = $state('');
	let frameDuration = $state('');
	type AttachmentRole = 'input' | 'mask' | 'markup';
	interface ImageAttachment { key: number; role: AttachmentRole; id: string; name: string; url: string }
	let attachments = $state<ImageAttachment[]>([]);
	let attachmentSequence = 0;
	let svgAuthor = $state('');
	let svgEffort = $state('');
	let inputFidelity = $state('');
	let moderation = $state('');
	let fileInput = $state<HTMLInputElement>();
	let overlayInput = $state<HTMLInputElement>();
	let pickingOverlay = $state<'mask' | 'markup'>('mask');
	let uploading = $state(false);
	let inputGeneration = 0;
	let submitting = $state(false);
	let error = $state('');
	let runIds = $state<string[]>([]);
	let selectedRunId = $state<string | null>(null);
	let currentRun = $state<ImageRun | null>(null);
	let usage = $state<ImageUsage | null>(null);
	interface RunContext { size: string | null; startedAt: number; submitted: boolean; model?: string; count?: number; prompt?: string }
	const runContexts = new Map<string, RunContext>();
	let runContext = $state<RunContext | null>(null);
	let liveRunId = $state<string | null>(null);
	let elapsedSeconds = $state(0);
	let previewUrls = $state<Record<string, string>>({});
	let loadingRun = $state(false);
	let submitFailed = $state(false);
	let brokenPreviews = $state<string[]>([]);
	let operation = 0;
	let timer: ReturnType<typeof setTimeout> | null = null;
	let modelRequest = 0;
	let uploadAbort: AbortController | null = null;
	let submitAbort: AbortController | null = null;
	let downloadAbort: AbortController | null = null;
	let usageAbort: AbortController | null = null;
	let activeScopeKey = '';
	let activeCapabilityKey = '';
	let pendingIntent: { fingerprint: string; key: string } | null = null;
	const chosenModel = $derived(models.find((model) => model.id === modelId));
	const modelGroups = $derived(groupModelProviders(models));
	const readiness = $derived(imageModelReadiness(chosenModel));
	const runActive = $derived(Boolean(currentRun && !currentRun.terminal));
	const busy = $derived(submitting || uploading || runActive || (loadingRun && !currentRun));
	const selectedStyle = $derived(IMAGE_STUDIO_STYLES.find((style) => style.id === styleId));
	const composedPrompt = $derived(composeImagePrompt(prompt, styleId));
	const inputs = $derived(attachments.filter((asset) => asset.role === 'input'));
	const overlay = $derived(attachments.find((asset) => asset.role !== 'input'));
	const hasInput = $derived(inputs.length > 0);
	const maxInputs = $derived(Math.min(16, capabilities?.max_image_input_count ?? 1));
	const variants = $derived((capabilities?.available_image_variants ?? []).map((variant) => {
		const [variantSize, variantQuality] = variant.split(':');
		return { size: variantSize, quality: variantQuality };
	}).filter(({ size: variantSize, quality: variantQuality }) => Boolean(variantSize && variantQuality)));
	const presetSizes = $derived([...new Set(variants.map((variant) => variant.size))]);
	const customLimits = $derived(capabilities?.image_custom_size);
	const custom = $derived(size === 'custom' && !!customLimits);
	const customSizeValid = $derived(!custom || validCustomImageSize(customSize, customLimits!));
	const requestedSize = $derived(custom ? customSize.trim().toLowerCase() : size);
	const qualities = $derived([...new Set(variants.filter((variant) => custom || variant.size === size).map((variant) => variant.quality))]);
	const gif = $derived(capabilities?.image_gif);
	const formats = $derived((capabilities?.image_output_formats ?? []).filter((value) => (value !== 'svg' || !hasInput) &&
		(value !== 'gif' || (gif && (gif.size_auto_supported !== false || customLimits || presetSizes.some((value) => value !== 'auto'))))));
	const format = $derived(formats.includes(outputFormat) ? outputFormat : '');
	const gifNeedsSize = $derived(format === 'gif' && gif?.size_auto_supported === false);
	const sizes = $derived(gifNeedsSize ? presetSizes.filter((value) => value !== 'auto') : presetSizes);
	const svgAuthors = $derived(format === 'svg' ? capabilities?.image_svg_author_models ?? [] : []);
	const svgEfforts = $derived(svgAuthors.find(({ model }) => model === svgAuthor)?.reasoning_efforts ?? []);
	const canMask = $derived(hasInput && format !== 'gif' && capabilities?.image_mask_supported === true);
	const canMarkup = $derived(hasInput && capabilities?.image_markup_supported === true);
	const attachmentConflict = $derived(inputs.length > maxInputs || !!(overlay && !(overlay.role === 'mask' ? canMask : canMarkup)));
	const backgrounds = $derived((capabilities?.image_backgrounds ?? []).filter((value) => value !== 'transparent' || ['', 'png', 'webp'].includes(format)));
	const selectedBackground = $derived(backgrounds.includes(background) ? background : '');
	const compressed = $derived(format === 'jpeg' || format === 'webp');
	const maxCount = $derived(format === 'svg' ? 1 : Math.min(capabilities?.max_image_count ?? 1, 10));
	const variantReady = $derived(qualities.includes(quality) && imageInteger(count, 1, maxCount) !== undefined);
	const compressionValue = $derived(compressed ? imageInteger(compression, 0, 100) : undefined);
	const frames = $derived(format === 'gif' && gif ? imageInteger(frameCount, gif.min_frame_count, gif.max_frame_count) : undefined);
	const duration = $derived(format === 'gif' && gif ? imageInteger(frameDuration, gif.min_frame_duration_ms, gif.max_frame_duration_ms) : undefined);
	const dimensions = $derived(imageDimensions(requestedSize));
	const gifBudgetExceeded = $derived(format === 'gif' && !!gif && !!dimensions && frames !== undefined &&
		dimensions[0] * dimensions[1] * frames * Number(count) > gif.max_total_pixels);
	const optionalFields = $derived({
		...(selectedBackground ? { background: selectedBackground } : {}),
		...(format ? { output_format: format } : {}),
		...(compressionValue !== undefined ? { output_compression: compressionValue } : {}),
		...(capabilities?.image_complexities?.includes(complexity) ? { complexity } : {}),
		...(frames !== undefined ? { frame_count: frames } : {}),
		...(duration !== undefined ? { frame_duration_ms: duration } : {}),
		...(capabilities?.image_moderation_options?.includes(moderation) ? { moderation } : {}),
		...(svgAuthors.some(({ model }) => model === svgAuthor) ? { svg_model: svgAuthor } : {}),
		...(svgEfforts.includes(svgEffort) ? { svg_reasoning_effort: svgEffort } : {})
	});
	const imageRequest = $derived(modelId === null ? null : {
		model_id: String(modelId), model_row_id: modelId, prompt: composedPrompt, size: requestedSize, quality, n: Number(count),
		...(styleId ? { style: styleId } : {}), ...(shareOnComplete && !$personalWorkspace ? { share: true } : {}), ...optionalFields
	});
	const editFields = $derived.by((): ImageEditFields | null => {
		if (!inputs.length) return null;
		const ids = inputs.map(({ id }) => id);
		return {
			...(ids.length === 1 ? { input_asset_id: ids[0] } : { input_asset_ids: ids }),
			...(overlay?.role === 'mask' ? { mask_asset_id: overlay.id } : {}),
			...(overlay?.role === 'markup' ? { markup_asset_id: overlay.id } : {}),
			...(capabilities?.image_input_fidelities?.includes(inputFidelity) ? { input_fidelity: inputFidelity } : {})
		};
	});
	const requestFingerprint = $derived(JSON.stringify([storageKey, imageRequest, editFields]));
	const canSubmit = $derived(imagesAllowed && !$personalWorkspace && !readiness && capabilities !== null && variantReady && !busy && Boolean(composedPrompt) &&
		!attachmentConflict && attachments.every(({ id }) => Boolean(id)));
	const estimate = $derived.by(() => {
		const rate = capabilities?.image_output_price_per_million;
		if (!rate || !chosenModel || !variantReady || !customSizeValid || format === 'gif' || format === 'svg') return null;
		const tokens = estimateImageOutputTokens(chosenModel.api_model_name ?? chosenModel.model_name, requestedSize, quality, Number(count));
		const usd = Number(rate);
		return tokens !== null && Number.isFinite(usd) && usd >= 0 ? { tokens, usd: tokens * usd / 1_000_000 } : null;
	});
	const currency = $derived(new Intl.NumberFormat(intlLocale(), { style: 'currency', currency: 'USD', maximumFractionDigits: 8 }));
	const developingRatio = $derived.by(() => {
		const [width, height] = (imageRequestAspectRatio(runContext?.size) ?? '1 / 1').split('/').map(Number);
		return width / height;
	});
	$effect(() => {
		const active = runActive;
		const startedAt = runContext?.startedAt;
		if (!active || startedAt === undefined) return;
		// This measures the local wait, not unreported server execution time.
		const updateElapsed = () => { elapsedSeconds = Math.max(0, Math.floor((Date.now() - startedAt) / 1000)); };
		updateElapsed();
		const clock = setInterval(updateElapsed, 1000);
		return () => clearInterval(clock);
	});
	$effect(() => {
		const fingerprint = requestFingerprint;
		untrack(() => {
			if (pendingIntent && pendingIntent.fingerprint !== fingerprint) pendingIntent = null;
		});
	});
	function canPublish(requestScope: ImageApiScope): boolean {
		return imagesAllowed && activeScopeKey === storageKey && requestScope.projectId === scope?.projectId;
	}
	function selectModel(event: Event) {
		const id = Number((event.currentTarget as HTMLSelectElement).value);
		if (!imagesAllowed || busy || modelId === id || !models.some((model) => model.id === id)) return;
		capabilityRequest++;
		capabilities = null;
		capabilitiesError = '';
		capabilitiesLoading = false;
		modelId = id;
		count = '1';
	}
	function saveOptions() {
		try { sessionStorage.setItem(preferenceKey, JSON.stringify(cachedOptions)); } catch { /* Storage is optional. */ }
	}
	function applyCapabilities(loaded: ImageCapabilities) {
		const first = loaded.available_image_variants?.[0]?.split(':');
		if (capabilities === null) {
			size = first?.[0] ?? '';
			quality = first?.[1] ?? '';
			count = '1';
			customSize = '';
			customSizeChecked = false;
			background = '';
			outputFormat = '';
			compression = '';
			complexity = '';
			moderation = '';
			svgAuthor = '';
			svgEffort = '';
			inputFidelity = '';
			frameCount = loaded.image_gif ? String(loaded.image_gif.default_frame_count) : '';
			frameDuration = loaded.image_gif ? String(loaded.image_gif.default_frame_duration_ms) : '';
		} else {
			const stillValid = size === 'custom' ? Boolean(loaded.image_custom_size)
				: loaded.available_image_variants?.some((variant) => variant.split(':')[0] === size);
			if (!stillValid) size = first?.[0] ?? '';
			if (Number(count) > loaded.max_image_count) count = String(loaded.max_image_count);
		}
		capabilities = loaded;
	}
	async function loadCapabilities(model: ImageModel, requestScope: ImageApiScope, generation: number, refresh = false) {
		if (!canPublish(requestScope)) return;
		requestScope = { ...requestScope, experience: beginExperienceLoad('lumen', 'resource.detail') };
		experienceState(requestScope.experience, 'loading', 1);
		capabilitiesLoading = true;
		capabilitiesError = '';
		try {
			const loaded = await imageStudioApi.capabilities(model.id, requestScope, refresh);
			if (generation !== capabilityRequest || !canPublish(requestScope)) { experienceDiscarded(requestScope.experience, 'stale'); return; }
			applyCapabilities(loaded);
			cachedOptions.last = { id: model.id, capabilities: loaded };
			saveOptions();
			experienceState(requestScope.experience, 'ready', 1);
			void experienceApplied(requestScope.experience, {}, () => generation === capabilityRequest && canPublish(requestScope));
		} catch (cause) {
			if (generation === capabilityRequest && canPublish(requestScope)) {
				capabilitiesError = message(cause); experienceState(requestScope.experience, 'error', 1);
				const displayedError = capabilitiesError;
				void experienceApplied(requestScope.experience, {}, () => generation === capabilityRequest && canPublish(requestScope) && capabilitiesError === displayedError);
			}
		} finally {
			if (generation === capabilityRequest) capabilitiesLoading = false;
		}
	}
	$effect(() => {
		const selected = chosenModel;
		const key = storageKey;
		const authenticated = Boolean(scope);
		const allowed = imagesAllowed;
		const ready = selected && !imageModelReadiness(selected);
		const capabilityKey = ready && authenticated ? `${key}:${selected.id}` : '';
		if (!allowed) return;
		if (capabilityKey === activeCapabilityKey && untrack(() => Boolean(capabilities || capabilitiesLoading))) return;
		activeCapabilityKey = capabilityKey;
		const currentScope = authenticated ? untrack(() => scope) : null;
		untrack(() => {
			const generation = ++capabilityRequest;
			capabilities = null;
			capabilitiesError = '';
			capabilitiesLoading = false;
			if (ready && currentScope) {
				if (cachedOptions.last?.id === selected.id) applyCapabilities(cachedOptions.last.capabilities);
				void loadCapabilities(selected, currentScope, generation);
			}
		});
	});
	$effect(() => {
		if (qualities.length && !qualities.includes(quality)) quality = qualities[0];
	});
	$effect(() => {
		if (outputFormat && format !== outputFormat) outputFormat = '';
		if (background && selectedBackground !== background) background = '';
		if (format === 'svg' && count !== '1') count = '1';
		if (gifNeedsSize && size === 'auto') size = sizes[0] ?? 'custom';
		if (format !== 'svg') svgAuthor = '';
		if (svgEffort && !svgEfforts.includes(svgEffort)) svgEffort = '';
	});

	function clearTimer() {
		if (timer) clearTimeout(timer);
		timer = null;
	}
	function clearPreviews() {
		downloadAbort?.abort();
		downloadAbort = null;
		for (const url of Object.values(previewUrls)) URL.revokeObjectURL(url);
		previewUrls = {};
		brokenPreviews = [];
		usageAbort?.abort();
		usageAbort = null;
		usage = null;
	}
	function clearInput() {
		inputGeneration += 1;
		uploadAbort?.abort();
		uploadAbort = null;
		uploading = false;
		for (const item of attachments) URL.revokeObjectURL(item.url);
		attachments = [];
		if (fileInput) fileInput.value = '';
		if (overlayInput) overlayInput.value = '';
	}
	function removeAttachment(item: ImageAttachment) {
		const aborting = uploading;
		if (aborting) {
			inputGeneration += 1;
			uploadAbort?.abort();
			uploadAbort = null;
			uploading = false;
		}
		const pairedOverlay = item.role === 'input' && inputs[0]?.key === item.key ? overlay : undefined;
		attachments = attachments.filter((entry) => {
			const drop = entry.key === item.key || entry.key === pairedOverlay?.key || (aborting && !entry.id);
			if (drop) URL.revokeObjectURL(entry.url);
			return !drop;
		});
	}
	function saveHistory(key: string, ids: string[]) {
		try { sessionStorage.setItem(key, JSON.stringify(ids.slice(0, 20))); } catch { /* Storage is optional. */ }
	}
	function readHistory(key: string): string[] {
		try {
			const ids: unknown = JSON.parse(sessionStorage.getItem(key) ?? '[]');
			return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string').slice(0, 20) : [];
		} catch { return []; }
	}
	function message(cause: unknown): string {
		const credit = dashboardCreditMessage(cause);
		if (credit) return credit;
		if (cause instanceof ApiError) {
			if (cause.status === 401 || cause.status === 403) return t('imageStudio.projectDenied');
			if (cause.status === 402) return t('imageStudio.quotaInsufficient');
			if (cause.status === 429) return t('imageStudio.rateLimited');
			if (cause.status === 400 || cause.status === 422 || cause.status === 409) return cause.message.slice(0, 250);
			return t('imageStudio.requestFailed', { status: cause.status });
		}
		return t('imageStudio.connectionFailed');
	}
	function displayStatus(status: string): string {
		return ({ queued: t('imageStudio.status.queued'), running: t('imageStudio.status.running'), waiting_resource: t('imageStudio.status.waitingResource'), finalizing: t('imageStudio.status.finalizing'), completed: t('imageStudio.status.completed'), failed: t('imageStudio.status.failed'), canceled: t('imageStudio.status.canceled') } as Record<string, string>)[status] ?? status;
	}
	function displayQuality(value: string): string {
		switch (value) {
			case 'auto': return t('imageStudio.quality.auto');
			case 'high': return t('imageStudio.quality.high');
			case 'xhigh': return t('imageStudio.quality.xhigh');
			case 'max': return t('imageStudio.quality.max');
			case 'medium': return t('imageStudio.quality.medium');
			case 'low': return t('imageStudio.quality.low');
			case 'standard': return t('imageStudio.quality.standard');
			case 'hd': return t('imageStudio.quality.hd');
			default: return value;
		}
	}
	function displaySize(value: string) {
		if (value === 'auto') return t('imageStudio.autoSize');
		const label = value.replace('x', ' × ');
		const dimensions = imageDimensions(value);
		if (!dimensions) return label;
		const [width, height] = dimensions;
		let a = width, b = height;
		while (b) [a, b] = [b, a % b];
		return t('imageStudio.gallery.aspect', { size: label, ratio: `${width / a}:${height / a}` });
	}

	async function loadModels(requestScope: ImageApiScope, generation: number, refresh = false) {
		if (!canPublish(requestScope)) return;
		requestScope = { ...requestScope, experience: beginExperienceLoad('lumen', 'resource.list') };
		experienceState(requestScope.experience, 'loading', 0);
		modelsLoading = true;
		modelsError = '';
		try {
			const loaded = await imageStudioApi.models(requestScope, refresh);
			if (generation !== modelRequest || !canPublish(requestScope)) { experienceDiscarded(requestScope.experience, 'stale'); return; }
			models = loaded.filter((model) => model.model_kind === 'image' && Number.isSafeInteger(model.id) && model.id > 0);
			cachedOptions.models = $state.snapshot(models);
			saveOptions();
			modelsLoaded = true;
			if (!models.some((model) => model.id === modelId)) modelId = models[0]?.id ?? null;
			experienceState(requestScope.experience, models.length ? 'ready' : 'empty', 0);
			void experienceApplied(requestScope.experience, {}, () => generation === modelRequest && canPublish(requestScope));
		} catch (cause) {
			if (generation === modelRequest && canPublish(requestScope)) {
				modelsError = message(cause); experienceState(requestScope.experience, 'error', 0);
				const displayedError = modelsError;
				void experienceApplied(requestScope.experience, {}, () => generation === modelRequest && canPublish(requestScope) && modelsError === displayedError);
			}
		} finally {
			if (generation === modelRequest) modelsLoading = false;
		}
	}
	async function loadRun(id: string, requestScope: ImageApiScope, generation: number) {
		if (generation !== operation || !canPublish(requestScope) || !scope) return;
		if (document.hidden || navigator.onLine === false) {
			clearTimer();
			timer = setTimeout(() => { void loadRun(id, requestScope, generation); }, 2000);
			return;
		}
		requestScope = { ...scope, experience: requestScope.experience ?? beginExperienceLoad('lumen', 'shared.stream') };
		loadingRun = true;
		try {
			const run = await imageStudioApi.run(id, requestScope);
			if (generation !== operation || selectedRunId !== id || !canPublish(requestScope)) { experienceDiscarded(requestScope.experience, 'stale'); return; }
			const firstCompletion = currentRun?.run_id !== run.run_id || currentRun?.status !== 'completed';
			const stateChanged = currentRun?.run_id !== run.run_id || currentRun?.status !== run.status || currentRun?.terminal !== run.terminal;
			currentRun = run;
			loadingRun = false;
			// Admission and polling are not terminal success. Only the native run's terminal status is observed.
			if (stateChanged) {
				experienceState(requestScope.experience, !run.terminal ? 'loading' : run.status === 'completed' ? 'ready' : run.status === 'failed' ? 'error' : 'disabled', 3);
				void experienceApplied(requestScope.experience, {}, () => generation === operation && selectedRunId === id && canPublish(requestScope) && currentRun?.status === run.status && currentRun?.terminal === run.terminal);
			}
			if (run.terminal) {
				if (run.status === 'completed' && firstCompletion) {
					// Restored jobs load lazily, when their tile is near the viewport.
					if (runContext?.submitted) void loadPreviews(run, requestScope, generation);
					void loadUsage(id, requestScope, generation);
					if (runContext?.submitted) galleryRevision += 1;
				}
			} else {
				// A job still running when the page opens belongs in front of the reader.
				if (stateChanged && !runContext?.submitted) galleryView = 'mine';
				clearTimer();
				timer = setTimeout(() => { void loadRun(id, requestScope, generation); }, 2000);
			}
		} catch (cause) {
			if (generation === operation && canPublish(requestScope)) {
				loadingRun = false;
				error = t('imageStudio.runLoadFailed', { message: message(cause) });
				experienceState(requestScope.experience, 'error', 3);
			}
		}
	}
	async function loadUsage(id: string, requestScope: ImageApiScope, generation: number) {
		const controller = new AbortController();
		usageAbort?.abort();
		usageAbort = controller;
		const timer = setTimeout(() => controller.abort(), 15_000);
		try {
			const result = await imageStudioApi.usage(id, requestScope, controller.signal);
			if (!controller.signal.aborted && generation === operation && selectedRunId === id && canPublish(requestScope)) usage = result;
		} catch {
			// Older or expired journals can omit usage. Do not invent a charge or hide images.
		} finally {
			clearTimeout(timer);
			if (usageAbort === controller) usageAbort = null;
		}
	}
	async function loadPreviews(run: ImageRun, requestScope: ImageApiScope, generation: number) {
		if (!canPublish(requestScope)) return;
		const controller = new AbortController();
		downloadAbort = controller;
		for (const asset of run.output_assets ?? []) {
			if (generation !== operation || controller.signal.aborted || !canPublish(requestScope) || !scope) return;
			if (previewUrls[asset.asset_id]) continue;
			try {
				const shown = imageRendition(asset, 'preview');
				const blob = await imageStudioApi.download(asset.asset_id, { ...scope, experience: requestScope.experience }, controller.signal, shown.variant);
				if (generation !== operation || controller.signal.aborted || !canPublish(requestScope)) { experienceDiscarded(requestScope.experience, 'stale'); return; }
				if (imageAssetExtension(asset.mime_type) && [shown.mime].flat().includes(blob.type)) {
					imageCache.put(shown.key, blob);
					previewUrls = { ...previewUrls, [asset.asset_id]: URL.createObjectURL(blob) };
					void experienceApplied(requestScope.experience, {}, () => generation === operation && !controller.signal.aborted && canPublish(requestScope));
				} else brokenPreviews = [...brokenPreviews, asset.asset_id];
			} catch (cause) {
				if (generation === operation && !controller.signal.aborted && canPublish(requestScope)) {
					brokenPreviews = [...brokenPreviews, asset.asset_id];
					error = t('imageStudio.previewLoadFailed', { message: message(cause) });
				}
			}
		}
	}
	function retryPreview(assetId: string) {
		if (!scope || !canPublish(scope) || !currentRun) return;
		brokenPreviews = brokenPreviews.filter((id) => id !== assetId);
		error = '';
		void loadPreviews(currentRun, scope, operation);
	}
	function selectRun(id: string, requestScope: ImageApiScope) {
		if (!canPublish(requestScope)) return;
		submitFailed = false;
		operation += 1;
		clearTimer();
		clearPreviews();
		if (currentRun) historyRuns = { ...historyRuns, [currentRun.run_id]: currentRun };
		error = '';
		currentRun = null;
		selectedRunId = id;
		liveRunId = null;
		runContext = runContexts.get(id) ?? { size: null, startedAt: Date.now(), submitted: false };
		void loadRun(id, requestScope, operation);
	}

	function resetStudio(clearAssets = true) {
		submitFailed = false;
		operation += 1;
		modelRequest += 1;
		capabilityRequest += 1;
		activeCapabilityKey = '';
		capabilities = null;
		capabilitiesLoading = false;
		capabilitiesError = '';
		clearTimer();
		clearPreviews();
		if (clearAssets) clearInput();
		submitAbort?.abort();
		pendingIntent = null;
		submitting = false;
		loadingRun = false;
		cachedOptions = {};
		modelsError = '';
		shareOnComplete = false;
		modelsLoading = false;
		models = [];
		modelsLoaded = false;
		modelId = null;
		runIds = [];
		selectedRunId = null;
		currentRun = null;
		runContexts.clear();
		runContext = null;
		liveRunId = null;
		error = '';
		imageCache.clear();
		historyRuns = {};
		historyRequested.clear();
		mineRunIds = null;
		measuredRatios = {};
		expanded = false;
	}
	$effect(() => {
		const nextScopeKey = scope ? storageKey : '';
		if (nextScopeKey === activeScopeKey) return;
		activeScopeKey = nextScopeKey;
		untrack(() => resetStudio());
	});
	$effect(() => {
		const denied = $serviceDenials('lumen-images_user');
		const assetsDenied = $serviceDenials('lumen-assets_editor');
		untrack(() => {
			if (denied) resetStudio(false);
			if (assetsDenied) clearInput();
		});
	});
	$effect(() => {
		const allowed = imagesAllowed;
		const key = storageKey;
		untrack(() => {
			if (!allowed || !scope) return;
			if (!modelsLoaded && !modelsLoading) {
				try {
					const cached = JSON.parse(sessionStorage.getItem(preferenceKey) ?? 'null') as CachedOptions | null;
					if (cached && Array.isArray(cached.models)) {
						cachedOptions = cached;
						models = cached.models;
						modelId = models.find(({ id }) => id === cached.last?.id)?.id ?? models[0]?.id ?? null;
					}
				} catch { /* Ignore unreadable session cache. */ }
				void loadModels(scope, modelRequest);
				runIds = readHistory(key);
				if (runIds[0]) selectRun(runIds[0], scope);
			} else if (selectedRunId && !currentRun?.terminal) {
				clearTimer();
				void loadRun(selectedRunId, scope, operation);
			} else if (runContext?.submitted && currentRun?.status === 'completed' && currentRun.output_assets?.some((asset) => !previewUrls[asset.asset_id])) {
				void loadPreviews(currentRun, scope, operation);
			}
		});
	});
	onDestroy(() => {
		modelRequest += 1;
		capabilityRequest += 1;
		operation += 1;
		clearTimer();
		clearPreviews();
		clearInput();
		submitAbort?.abort();
		imageCache.clear();
	});

	async function selectFile(event: Event, role: AttachmentRole = 'input') {
		const picker = event.currentTarget as HTMLInputElement;
		const files = Array.from(picker.files ?? []);
		picker.value = '';
		if (!assetsAllowed || activeScopeKey !== storageKey || busy || !scope || !files.length) return;
		if (files.some((file) => role === 'input' ? !isChatImageMime(file.type) : file.type !== 'image/png')) {
			error = t(role === 'input' ? 'imageStudio.invalidFile' : 'imageStudio.advanced.overlayHelp');
			return;
		}
		if (role === 'input') {
			if (files.length > maxInputs || (maxInputs > 1 && files.length + inputs.length > maxInputs)) {
				error = t('imageStudio.advanced.inputLimit', { max: maxInputs });
				return;
			}
			if (maxInputs === 1) {
				if (inputs.length > 1) return;
				clearInput();
			}
		} else {
			if (files.length !== 1 || (role === 'mask' ? !canMask : !canMarkup)) return;
			if (overlay) removeAttachment(overlay);
		}
		const generation = inputGeneration;
		const controller = new AbortController();
		uploadAbort = controller;
		const requestScope = { ...scope, experience: beginExperienceAction('lumen', 'attach', 'resource.detail') };
		experienceState(requestScope.experience, 'loading', 5);
		const added = files.map((file) => ({ key: ++attachmentSequence, role, id: '', name: file.name, url: URL.createObjectURL(file) }));
		attachments = [...attachments, ...added];
		uploading = true;
		error = '';
		try {
			for (const [index, file] of files.entries()) {
				const asset = await imageStudioApi.upload(file, requestScope, controller.signal);
				if (generation !== inputGeneration || !assetsAllowed || activeScopeKey !== storageKey || requestScope.projectId !== scope?.projectId) { experienceDiscarded(requestScope.experience, 'stale'); return; }
				const attachment = attachments.find(({ key }) => key === added[index].key);
				if (attachment) { attachment.id = asset.id; attachment.name = asset.name; }
			}
			experienceState(requestScope.experience, 'ready', 5);
			void experienceApplied(requestScope.experience, {}, () => generation === inputGeneration && assetsAllowed && activeScopeKey === storageKey && requestScope.projectId === scope?.projectId);
		} catch (cause) {
			if (generation !== inputGeneration || !assetsAllowed || activeScopeKey !== storageKey || requestScope.projectId !== scope?.projectId) { experienceDiscarded(requestScope.experience, 'stale'); return; }
			error = t('imageStudio.uploadFailed', { message: message(cause) });
			experienceState(requestScope.experience, 'error', 5);
		} finally {
			if (uploadAbort === controller) {
				uploadAbort = null;
				uploading = false;
			}
		}
	}
	async function submit() {
		const request = imageRequest;
		if (!canSubmit || !scope || !request || !canPublish(scope)) return;
		if (!customSizeValid) {
			customSizeChecked = true;
			expanded = true;
			void tick().then(() => customSizeField?.focus());
			return;
		}
		if (gifBudgetExceeded || (format === 'gif' && (frames === undefined || duration === undefined)) ||
			(compressed && compression != null && compression !== '' && compressionValue === undefined)) return;
		const requestScope = { ...scope, experience: beginExperienceAction('lumen', 'submit', 'shared.stream') };
		experienceState(requestScope.experience, 'loading', 2);
		const generation = ++operation;
		const controller = new AbortController();
		submitAbort = controller;
		clearTimer();
		clearPreviews();
		if (currentRun) historyRuns = { ...historyRuns, [currentRun.run_id]: currentRun };
		currentRun = null;
		galleryView = 'mine';
		selectedRunId = null;
		liveRunId = null;
		const context: RunContext = { size: requestedSize, startedAt: Date.now(), submitted: true, model: chosenModel?.display_name || chosenModel?.model_name, count: Number(count), prompt: composedPrompt };
		runContext = context;
		error = '';
		submitFailed = false;
		submitting = true;
		try {
			const fingerprint = requestFingerprint;
			const idempotencyKey = pendingIntent?.fingerprint === fingerprint ? pendingIntent.key : crypto.randomUUID();
			pendingIntent = { fingerprint, key: idempotencyKey };
			const descriptor = await imageStudioApi.submit(editFields ? 'edits' : 'generations', editFields ? { ...request, ...editFields } : request, requestScope, idempotencyKey, controller.signal);
			if (generation !== operation || !canPublish(requestScope)) { experienceDiscarded(requestScope.experience, 'stale'); return; }
			pendingIntent = null;
			shareOnComplete = false;
			// A completed admission or known history ID is replay, not a new live result.
			liveRunId = !runIds.includes(descriptor.run_id) && !['completed', 'failed', 'canceled'].includes(descriptor.status) ? descriptor.run_id : null;
			runContexts.set(descriptor.run_id, context);
			runIds = [descriptor.run_id, ...runIds.filter((id) => id !== descriptor.run_id)].slice(0, 20);
			saveHistory(storageKey, runIds);
			selectedRunId = descriptor.run_id;
			void experienceApplied(requestScope.experience, {}, () => generation === operation && canPublish(requestScope));
			void loadRun(descriptor.run_id, requestScope, generation);
			void closeComposer(true);
		} catch (cause) {
			if (generation === operation && canPublish(requestScope)) {
				error = message(cause);
				submitFailed = true;
				expanded = true;
				experienceState(requestScope.experience, 'error', 2);
				if (controller.signal.aborted) experienceDiscarded(requestScope.experience, 'aborted');
				else if (!(cause instanceof ApiError && cause.status >= 400 && cause.status < 500)) experienceDiscarded(requestScope.experience, 'unknown');
			}
		} finally {
			if (submitAbort === controller) submitAbort = null;
			if (generation === operation) submitting = false;
		}
	}
	const developing = $derived(Boolean(currentRun && !currentRun.terminal));
	const runFailed = $derived(currentRun?.status === 'failed');
	const rejected = $derived(submitFailed && Boolean(error));
	const waitingBox = $derived(submitting || rejected || developing || runFailed ||
		Boolean(selectedRunId && loadingRun && !currentRun && runContext?.submitted));
	const boxFailure = $derived(rejected ? { title: t('imageStudio.jobFailedTitle'), detail: error }
		: runFailed ? { title: t('imageStudio.jobFailedTitle'), detail: t('imageStudio.jobFailed') } : null);
	async function cancel() {
		if (!scope || !canPublish(scope) || !selectedRunId || currentRun?.terminal) return;
		const requestScope = { ...scope, experience: beginExperienceAction('lumen', 'cancel', 'shared.stream') };
		const generation = operation;
		try {
			await imageStudioApi.cancel(selectedRunId, requestScope);
			// A cancellation response is only a request; read the actual run before changing its displayed state.
			if (generation === operation && canPublish(requestScope) && selectedRunId && scope) void loadRun(selectedRunId, { ...scope, experience: requestScope.experience }, generation);
			else experienceDiscarded(requestScope.experience, 'stale');
		} catch (cause) { if (generation === operation && canPublish(requestScope)) error = t('imageStudio.cancelFailed', { message: message(cause) }); }
	}

	async function closeComposer(accepted = false) {
		expanded = false;
		if (advanced) advanced.open = false;
		await tick();
		// The prompt is disabled while a job runs; the gallery then takes focus.
		if (accepted && (!document.activeElement || document.activeElement === document.body || (document.activeElement as HTMLTextAreaElement).disabled)) {
			const panel = document.querySelector<HTMLElement>('[role="tabpanel"]:not([hidden])');
			panel?.focus({ preventScroll: true });
		}
		// The new tiles are at the top of the grid.
		if (accepted) document.getElementById('main-content')?.scrollTo?.({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
	}
	function openComposer() {
		if (imagesAllowed) expanded = true;
	}
	function escapeComposer() {
		if (advanced?.open) {
			advanced.open = false;
			advanced.querySelector('summary')?.focus();
		} else void closeComposer();
	}

	/* The current job is drawn by the lead tiles, unless it is an older result the gallery already lists. */
	const currentListed = $derived(Boolean(selectedRunId && currentRun?.status === 'completed' && !runContext?.submitted && mineRunIds?.includes(selectedRunId)));
	const hiddenRunIds = $derived(selectedRunId && !currentListed ? [selectedRunId] : []);
	const historyIds = $derived(mineRunIds === null ? [] : runIds.filter((id) => id !== selectedRunId && !mineRunIds!.includes(id)));
	const pendingCount = $derived(Math.min(Math.max(runContext?.count ?? 1, 1), 10));
	const resultAssets = $derived(currentRun?.status === 'completed' ? currentRun.output_assets ?? [] : []);
	function leadCount(view: ImageGalleryView): number {
		if (view !== 'mine' || !imagesAllowed) return 0;
		return historyIds.length + (submitting || (selectedRunId && !currentListed) ? 1 : 0);
	}

	$effect(() => {
		if (galleryView !== 'mine' || !imagesAllowed || !scope) return;
		const wanted = historyIds.filter((id) => !historyRuns[id] && !historyRequested.has(id));
		if (!wanted.length) return;
		untrack(() => {
			const requestScope = scope!;
			const key = storageKey;
			for (const id of wanted) historyRequested.add(id);
			const next = async () => {
				for (let id = wanted.shift(); id; id = wanted.shift()) {
					try {
						const run = await imageStudioApi.run(id, requestScope);
						if (key !== storageKey || !canPublish(requestScope)) return;
						if (run?.run_id === id) historyRuns = { ...historyRuns, [id]: run };
					} catch { /* The tile stays selectable; selecting it reports the error. */ }
				}
			};
			void next();
			void next();
		});
	});
	function forgetRun(id: string) {
		runIds = runIds.filter((entry) => entry !== id);
		saveHistory(storageKey, runIds);
	}

	function assetSource(asset: ImageOutputAsset, wanted: ImageVariant) {
		const shown = imageRendition(asset, wanted);
		const read = (variant?: ImageVariant) => (signal: AbortSignal) => {
			if (!scope) return Promise.reject(new Error('signed out'));
			return imageStudioApi.download(asset.asset_id, scope, signal, variant);
		};
		return { key: shown.key, mime: shown.mime, load: read(shown.variant), original: shown.variant ? read() : undefined };
	}
	const usageText = $derived.by(() => {
		if (!usage) return null;
		const units = usage.components.find(({ kind }) => kind === 'image_units');
		return units
			? t('imageStudio.options.unitUsage', { count: new Intl.NumberFormat(intlLocale()).format(Number(units.quantity)), cost: currency.format(Number(units.cost_usd)) })
			: t('imageStudio.options.usage', { input: usage.prompt_tokens, output: usage.completion_tokens, cost: currency.format(Number(usage.raw_cost)) });
	});
	function viewerTarget(runId: string, asset: ImageOutputAsset): ViewerTarget {
		const current = runId === selectedRunId;
		return {
			runId,
			asset: { asset_id: asset.asset_id, mime_type: asset.mime_type, width: asset.width, height: asset.height },
			source: assetSource(asset, 'preview'),
			model: (current ? runContext?.model : null) || (current ? currentRun?.model_name : historyRuns[runId]?.model_name),
			prompt: current ? runContext?.prompt : null,
			usageText: current ? usageText : null
		};
	}
	const resultRatio = (asset: ImageOutputAsset) => measuredRatios[asset.asset_id] ?? tileRatio(asset, runContext?.size);
</script>

{#snippet resultCaption(index: number)}
	<span class="caption">
		{#if runContext?.prompt}<span class="caption-prompt">{runContext.prompt}</span>{/if}
		{#if runContext?.model || currentRun?.model_name}<span>{t('imageStudio.model')}: {runContext?.model || currentRun?.model_name}</span>{/if}
		<!-- Usage is per request, so only its first picture carries it. -->
		{#if usageText && index === 0}<span>{usageText}</span>{/if}
	</span>
{/snippet}

{#snippet lead(view: ImageGalleryView, open: (target: ViewerTarget) => void)}
	{#if view === 'mine'}
		{#if submitting || developing}
			{#each Array.from({ length: pendingCount }, (_, index) => index) as index (index)}
				<div class="tile job" style:--r={developingRatio} role="group" aria-label={index === 0 ? t('imageStudio.developing') : undefined}>
					<ImageEffectBox generating ratio={developingRatio} delay={batchDelay(index)} showStatus={false} />
					{#if index === 0}
						{#if developing}<span class="sr-only" aria-busy="true">{t('imageStudio.developing')}</span>{/if}
						<div class="job-info">
							<span role="status" class="job-status">{submitting ? t('imageStudio.submitting') : currentRun ? displayStatus(currentRun.status) : ''}</span>
							{#if developing}
								<span>{runContext?.submitted ? t('imageStudio.elapsedSinceRequest', { seconds: elapsedSeconds }) : t('imageStudio.elapsedSinceView', { seconds: elapsedSeconds })}</span>
								<span class="job-detail">{runContext?.size === 'auto' ? t('imageStudio.requestedAutoSize') : runContext?.size ? t('imageStudio.requestedSize', { size: runContext.size.replace('x', ' × ') }) : t('imageStudio.requestedSizeUnknown')}</span>
								{#if runContext?.model || currentRun?.model_name}<span class="job-detail">{t('imageStudio.model')}: {runContext?.model || currentRun?.model_name}</span>{/if}
								<span class="job-detail">{t('imageStudio.processing')}</span>
								<Button size="sm" variant="danger-outline" onclick={cancel}>{t('imageStudio.cancelJob')}</Button>
							{/if}
						</div>
					{/if}
				</div>
			{/each}
		{:else if selectedRunId && !currentListed}
			{#if !currentRun}
				<div class="tile job message" style:--r={developingRatio}>
					{#if loadingRun}<LoadingState variant="inline" label={t('imageStudio.checkingJob')} />
					{:else}
						<Button size="sm" variant="secondary" disabled={!imagesAllowed} onclick={() => scope && selectedRunId && selectRun(selectedRunId, scope)}>{t('imageStudio.recheckStatus')}</Button>
					{/if}
				</div>
			{:else if runFailed}
				<div class="tile job message failed" style:--r={developingRatio} role="alert">
					<strong>{t('imageStudio.jobFailedTitle')}</strong>
					<span>{t('imageStudio.jobFailed')}</span>
					{#if runContext?.submitted}<Button variant="secondary" size="sm" disabled={!canSubmit || gifBudgetExceeded} onclick={() => { void submit(); }}>{t('imageStudio.retry')}</Button>{/if}
				</div>
			{:else if currentRun.status === 'canceled'}
				<div class="tile job message" style:--r={developingRatio} role="status">{t('imageStudio.jobCanceled')}</div>
			{:else if currentRun.status === 'completed' && !resultAssets.length}
				<div class="tile job message" style:--r={developingRatio}><Alert tone="warning">{t('imageStudio.noOutputImages')}</Alert></div>
			{:else}
				{#each resultAssets as asset, index (asset.asset_id)}
					{@const ratio = resultRatio(asset)}
					{#if runContext?.submitted}
						<div class="tile result" style:--r={ratio}>
							<ImageEffectBox src={previewUrls[asset.asset_id] ?? ''} alt={t('imageStudio.generatedImage')} {ratio}
								live={liveRunId === currentRun.run_id} generating={liveRunId === currentRun.run_id} delay={batchDelay(index)}
								assetKey={asset.asset_id} showStatus={false}
								onsize={(width, height) => { rememberImageRatio(asset.asset_id, width, height); measuredRatios = { ...measuredRatios, [asset.asset_id]: width / height }; }}
								failure={brokenPreviews.includes(asset.asset_id) ? { title: t('imageStudio.gallery.imageUnavailable') } : null}>
								{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => retryPreview(asset.asset_id)}>{t('imageStudio.retry')}</Button>{/snippet}
							</ImageEffectBox>
							{#if !brokenPreviews.includes(asset.asset_id)}
								<button type="button" class="tile-open" aria-label={t('imageStudio.gallery.details')} onclick={() => open(viewerTarget(currentRun!.run_id, asset))}>{@render resultCaption(index)}</button>
							{/if}
						</div>
					{:else}
						{@const source = assetSource(asset, 'thumb')}
						<button type="button" class="tile result" style:--r={ratio} onclick={() => open(viewerTarget(currentRun!.run_id, asset))}>
							{#if brokenPreviews.includes(asset.asset_id) || !imageAssetExtension(asset.mime_type)}
								<span class="tile-failure">{t('imageStudio.gallery.imageUnavailable')}</span>
							{:else}
								<LazyImage cache={imageCache} cacheKey={source.key} load={source.load} mime={source.mime} assetId={asset.asset_id} alt={t('imageStudio.generatedImage')}
									onsize={(width, height) => { measuredRatios = { ...measuredRatios, [asset.asset_id]: width / height }; }}
									onerror={(cause) => { brokenPreviews = [...brokenPreviews, asset.asset_id]; if (cause) error = t('imageStudio.previewLoadFailed', { message: message(cause) }); }} />
							{/if}
							{@render resultCaption(index)}
						</button>
					{/if}
				{/each}
			{/if}
		{/if}
		{#each historyIds as id (id)}
			{@const run = historyRuns[id]}
			{@const label = t('imageStudio.jobLabel', { number: runIds.length - runIds.indexOf(id), id: id.slice(0, 8) })}
			{@const asset = run?.status === 'completed' ? run.output_assets?.[0] : undefined}
			<div class="tile job message history" style:--r={asset ? measuredRatios[asset.asset_id] ?? tileRatio(asset) : 1}>
				{#if asset && imageAssetExtension(asset.mime_type)}
					{@const source = assetSource(asset, 'thumb')}
					<LazyImage cache={imageCache} cacheKey={source.key} load={source.load} mime={source.mime} assetId={asset.asset_id} fit="contain"
						onsize={(width, height) => { measuredRatios = { ...measuredRatios, [asset.asset_id]: width / height }; }} />
				{:else if run}
					<strong>{displayStatus(run.status)}</strong>
				{/if}
				<button type="button" class="tile-open" aria-label={run ? `${label} · ${displayStatus(run.status)}` : label} onclick={() => scope && selectRun(id, scope)}>
					<span class="caption">{label}</span>
				</button>
				{#if run?.status === 'failed' || run?.status === 'canceled'}
					<span class="forget"><Button size="xs" variant="secondary" onclick={() => forgetRun(id)}>{t('imageStudio.gallery.dismissJob')}</Button></span>
				{/if}
			</div>
		{/each}
	{/if}
{/snippet}

{#snippet textChat()}
	<Button href="/dashboard/chat" variant="ghost" size="sm" class="studio-text-chat" title={t('imageStudio.textChat')}>
		<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H4l2.3-2.9A8 8 0 1 1 21 12Z" stroke-linejoin="round" /></svg>
		<span class="text-chat-label">{t('imageStudio.textChat')}</span>
	</Button>
{/snippet}

<div class="studio">
	<div class="notices">
		<LumenPermissionNotice leaves={['lumen-images_user', 'lumen-assets_editor']} />
		<PersonalWorkspaceNotice />
	</div>
	{#if imagesAllowed && scope}
		{#key storageKey}<ImageGallery bind:view={galleryView} bind:mineRunIds {scope} cache={imageCache} canShare={!$personalWorkspace} revision={galleryRevision} {displayQuality} {hiddenRunIds} {leadCount} {lead} actions={textChat} />{/key}
	{:else}
		<header class="plain-bar"><h1>{t('imageStudio.gallery.dashboardTitle')}</h1>{@render textChat()}</header>
	{/if}

	<div class="dock-slot" class:expanded>
		<div class="composer-layer" use:dialogFocus={{ enabled: expanded, onEscape: escapeComposer, initialFocus: '#studio-prompt' }}
			role={expanded ? 'dialog' : undefined} aria-modal={expanded ? 'true' : undefined} aria-labelledby={expanded ? `${uid}-composer` : undefined} tabindex="-1">
			{#if expanded}<button type="button" class="scrim" tabindex="-1" aria-label={commonT('actions.close')} onclick={() => closeComposer()}></button>{/if}
			<!-- svelte-ignore a11y_no_noninteractive_element_interactions (Ctrl/Cmd+Enter submits from the prompt) -->
			<form class="composer" aria-label={t('imageStudio.request')} onsubmit={(event) => { event.preventDefault(); void submit(); }}
				onkeydown={(event) => { if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && !event.isComposing) { event.preventDefault(); void submit(); } }}>
				{#if expanded}
					<header class="composer-heading">
						<h2 id={`${uid}-composer`}>{t('imageStudio.newImage')}</h2>
						<Button variant="ghost" size="sm" onclick={() => closeComposer()}>{commonT('actions.close')}</Button>
					</header>
				{/if}
				{#if modelsError}<Alert tone="danger" title={t('imageStudio.modelsLoadFailed')}>{modelsError} <Button variant="subtle" disabled={!imagesAllowed} onclick={() => imagesAllowed && scope && loadModels(scope, ++modelRequest, true)}>{t('imageStudio.retry')}</Button></Alert>{/if}
				{#if rejected}<Alert tone="danger" title={t('imageStudio.jobFailedTitle')}>{error} <Button variant="subtle" disabled={!canSubmit || gifBudgetExceeded} onclick={() => { void submit(); }}>{t('imageStudio.retry')}</Button></Alert>
				{:else if error}<Alert tone="danger">{error} {#if selectedRunId}<Button variant="subtle" disabled={!imagesAllowed} onclick={() => scope && selectedRunId && selectRun(selectedRunId, scope)}>{t('imageStudio.recheckStatus')}</Button>{/if}</Alert>{/if}

				<div class="prompt-row">
					<TextareaInput id="studio-prompt" class="composer-prompt" bind:value={prompt} rows={expanded ? 4 : 1} ariaLabel={t('imageStudio.prompt')} ariaDescribedBy={selectedStyle && expanded ? 'studio-input-note studio-style-note' : 'studio-input-note'} placeholder={hasInput ? t('imageStudio.referencePlaceholder') : t('imageStudio.promptPlaceholder')} disabled={!imagesAllowed || busy} oninput={openComposer} />
					<div class="dock-actions" hidden={expanded}>
						<Button variant="secondary" ariaExpanded={expanded} disabled={!imagesAllowed} onclick={openComposer}>{t('imageStudio.composer.open')}{#if attachments.length} ({attachments.length}){/if}</Button>
						<Button type="submit" variant="primary" disabled={!canSubmit || gifBudgetExceeded}>{#if submitting}<LoadingState variant="control" label={t('imageStudio.submitting')} />{:else}{t('imageStudio.createImage')}{/if}</Button>
					</div>
				</div>
				<p id="studio-input-note" class="sr-only">{t('imageStudio.attachmentHelp')}</p>

				<div class="options" hidden={!expanded}>
					<div class="example-row" role="group" aria-label={t('imageStudio.gallery.examples')}>
						<span class="muted">{t('imageStudio.gallery.examples')}</span>
						<div class="chips">
							{#each examples as example (example)}
								<button type="button" class="preset" disabled={!imagesAllowed || busy} onclick={() => { prompt = t(`imageStudio.gallery.example.${example}.prompt`); }}>{t(`imageStudio.gallery.example.${example}.label`)}</button>
							{/each}
						</div>
					</div>

					<div class="composer-options">
						<div class="model-field">
							<Field label={t('imageStudio.model')} for="studio-model">
								<SelectInput id="studio-model" value={modelId === null ? '' : String(modelId)} onchange={selectModel} disabled={!imagesAllowed || !models.length || busy}>
									<option value="" disabled>{t('imageStudio.selectModel')}</option>
									{#each modelGroups as group (group.key)}
										<optgroup label={group.label ?? t('modelPicker.otherProvider')}>
											{#each group.models as row (row.id)}
												{@const reason = modelBillingReason(row)}
												<option value={String(row.id)} disabled={reason !== null}>{reason === null ? row.display_name : t('modelBilling.option', { name: row.display_name, reason })}</option>
											{/each}
										</optgroup>
									{/each}
								</SelectInput>
							</Field>
						</div>
						<Field label={t('imageStudio.size')} for="studio-size"><SelectInput id="studio-size" bind:value={size} disabled={!imagesAllowed || busy || (!sizes.length && !customLimits)}>{#each sizes as option (option)}<option value={option}>{displaySize(option)}</option>{/each}{#if customLimits}<option value="custom">{t('imageStudio.options.custom')}</option>{/if}</SelectInput></Field>
						<Field label={t('imageStudio.qualityLabel')} for="studio-quality"><SelectInput id="studio-quality" bind:value={quality} disabled={!imagesAllowed || busy || !qualities.length}>{#each qualities as option (option)}<option value={option}>{displayQuality(option)}</option>{/each}</SelectInput></Field>
						<Field label={t('imageStudio.imageCount')} for="studio-count"><SelectInput id="studio-count" bind:value={count} disabled={!imagesAllowed || busy || !capabilities || maxCount < 1}>{#each Array.from({ length: maxCount }, (_, index) => index + 1) as option (option)}<option value={String(option)}>{option}</option>{/each}</SelectInput></Field>
					</div>
					{#if custom}
						{@const number = new Intl.NumberFormat(intlLocale())}
						{@const limits = { multiple: number.format(customLimits!.dimension_multiple), edge: number.format(customLimits!.max_edge), ratio: number.format(customLimits!.max_aspect_ratio), min: number.format(customLimits!.min_pixels), max: number.format(customLimits!.max_pixels) }}
						{@const help = t('imageStudio.options.sizeHelp', limits)}
						<div onfocusout={() => { if (customSize) customSizeChecked = true; }}>
							<Field label={t('imageStudio.options.custom')} for="studio-custom-size" help={help} error={customSizeChecked && !customSizeValid ? t('imageStudio.options.badSize', { limits: help }) : undefined}>
								<TextInput id="studio-custom-size" bind:value={customSize} bind:element={customSizeField} placeholder="1024x1024" maxlength={9} disabled={busy || !imagesAllowed} ariaInvalid={customSizeChecked && !customSizeValid} />
							</Field>
						</div>
					{/if}

					<div class="style-presets" role="group" aria-label={t('imageStudio.styles')}>
						<span class="muted">{t('imageStudio.styles')}</span>
						<div class="chips">
							{#each IMAGE_STUDIO_STYLES as style (style.id)}
								<button type="button" class="preset" aria-pressed={styleId === style.id} disabled={!imagesAllowed || busy} onclick={() => { styleId = styleId === style.id ? null : style.id; }}>
									<img src={style.image} alt="" width="18" height="18" decoding="async" loading="lazy" />
									{t(style.labelKey)}
								</button>
							{/each}
						</div>
					</div>
					{#if selectedStyle}
						<div class="style-note">
							<p id="studio-style-note" class="muted"><span>{t('imageStudio.styleLabel', { style: t(selectedStyle.labelKey) })}</span> {t('imageStudio.styleNote', { suffix: `스타일: ${selectedStyle.instruction}` })}</p>
							<Button variant="ghost" size="sm" onclick={() => { if (imagesAllowed) styleId = null; }} disabled={!imagesAllowed || busy}>{t('imageStudio.clearStyle')}</Button>
						</div>
					{/if}
					{#if assetsAllowed}
						{#each attachments as item (item.key)}
							<div class="attachment">
								<img src={item.url} alt={t('imageStudio.inputPreview')} />
								<div class="attachment-meta">
									<p class="attachment-name">{#if item.role !== 'input'}{t(item.role === 'mask' ? 'imageStudio.advanced.mask' : 'imageStudio.advanced.markup')} · {/if}{item.name}</p>
									{#if item.id}<p role="status" class="muted">{t('imageStudio.uploadComplete', { name: item.name })}</p>{:else if uploading}<LoadingState variant="inline" label={t('imageStudio.uploading')} />{/if}
								</div>
								<Button variant="ghost" size="sm" ariaLabel={attachments.length === 1 ? t('imageStudio.removeAttachment') : t('imageStudio.advanced.remove', { name: item.name })} onclick={() => removeAttachment(item)} disabled={submitting || runActive}>{t('imageStudio.remove')}</Button>
							</div>
						{/each}
					{/if}

					<div class="attach-row">
						<Button variant="secondary" onclick={() => assetsAllowed && fileInput?.click()} disabled={busy || !assetsAllowed || (maxInputs > 1 ? inputs.length >= maxInputs : inputs.length > 1)}>{hasInput && maxInputs === 1 ? t('imageStudio.replaceImage') : t('imageStudio.attachImage')}</Button>
						<input bind:this={fileInput} type="file" accept="image/png,image/jpeg,image/webp" multiple={maxInputs > 1} class="sr-only" tabindex="-1" aria-label={t('imageStudio.inputImage')} onchange={(event) => selectFile(event)} disabled={busy || !assetsAllowed || (maxInputs > 1 ? inputs.length >= maxInputs : inputs.length > 1)} />
						{#if canMask}<Button variant="secondary" disabled={busy || !assetsAllowed} onclick={() => { pickingOverlay = 'mask'; overlayInput?.click(); }}>{t('imageStudio.advanced.mask')}</Button>{/if}
						{#if canMarkup}<Button variant="secondary" disabled={busy || !assetsAllowed} onclick={() => { pickingOverlay = 'markup'; overlayInput?.click(); }}>{t('imageStudio.advanced.markup')}</Button>{/if}
						{#if canMask || canMarkup}<input bind:this={overlayInput} type="file" accept="image/png" hidden aria-label={t('imageStudio.advanced.overlayFile')} onchange={(event) => selectFile(event, pickingOverlay)} disabled={busy || !assetsAllowed} />{/if}
					</div>

					<details class="advanced" bind:this={advanced}>
						<summary>{t('imageStudio.options.title')}</summary>
						<fieldset class="advanced-options" disabled={!imagesAllowed || busy || !capabilities}>
							<legend class="sr-only">{t('imageStudio.options.title')}</legend>
						{#if capabilities?.image_complexities?.length}
							<Field label={t('imageStudio.options.complexity')} for="studio-complexity"><SelectInput id="studio-complexity" bind:value={complexity}><option value="">{t('imageStudio.options.default')}</option>{#each capabilities.image_complexities as value (value)}<option {value}>{displayQuality(value)}</option>{/each}</SelectInput></Field>
						{/if}
						{#if formats.length}
							<Field label={t('imageStudio.options.format')} for="studio-format"><SelectInput id="studio-format" bind:value={outputFormat}><option value="">{t('imageStudio.options.default')}</option>{#each formats as value (value)}<option {value}>{value.toUpperCase()}</option>{/each}</SelectInput></Field>
						{/if}
						{#if backgrounds.length}
							<Field label={t('imageStudio.options.background')} for="studio-background"><SelectInput id="studio-background" bind:value={background}><option value="">{t('imageStudio.options.default')}</option>{#each backgrounds as value (value)}<option {value}>{value === 'transparent' ? t('imageStudio.options.transparent') : value === 'opaque' ? t('imageStudio.options.opaque') : displayQuality(value)}</option>{/each}</SelectInput></Field>
						{/if}
						{#if capabilities?.image_moderation_options?.length}
							<Field label={t('imageStudio.advanced.moderation')} for="studio-moderation"><SelectInput id="studio-moderation" bind:value={moderation}><option value="">{t('imageStudio.options.default')}</option>{#each capabilities.image_moderation_options as value (value)}<option {value}>{displayQuality(value)}</option>{/each}</SelectInput></Field>
						{/if}
						{#if hasInput && capabilities?.image_input_fidelities?.length}
							<Field label={t('imageStudio.advanced.fidelity')} for="studio-fidelity"><SelectInput id="studio-fidelity" bind:value={inputFidelity}><option value="">{t('imageStudio.options.default')}</option>{#each capabilities.image_input_fidelities as value (value)}<option {value}>{displayQuality(value)}</option>{/each}</SelectInput></Field>
						{/if}
						{#if svgAuthors.length}
							<Field label={t('imageStudio.advanced.svgAuthor')} for="studio-svg-author"><SelectInput id="studio-svg-author" bind:value={svgAuthor}><option value="">{t('imageStudio.options.default')}</option>{#each svgAuthors as author (author.model)}<option value={author.model}>{author.model}</option>{/each}</SelectInput></Field>
						{/if}
						{#if svgEfforts.length}
							<Field label={chatT('input.reasoningEffort')} for="studio-svg-effort"><SelectInput id="studio-svg-effort" bind:value={svgEffort}><option value="">{t('imageStudio.options.default')}</option>{#each svgEfforts as value (value)}<option {value}>{effortLabel(value)}</option>{/each}</SelectInput></Field>
						{/if}
						{#if compressed}
							<Field label={t('imageStudio.options.compression')} for="studio-compression" help={t('imageStudio.options.compressionHelp')}>
								<TextInput id="studio-compression" type="number" min={0} max={100} step={1} bind:value={compression} />
							</Field>
						{/if}
						{#if format === 'gif' && gif}
							<Field label={t('imageStudio.options.frames')} for="studio-frames"><SelectInput id="studio-frames" bind:value={frameCount}>{#each Array.from({ length: gif.max_frame_count - gif.min_frame_count + 1 }, (_, index) => gif!.min_frame_count + index) as value (value)}<option value={String(value)}>{value}</option>{/each}</SelectInput></Field>
							<Field label={t('imageStudio.options.frameDuration')} for="studio-frame-duration" help={t('imageStudio.options.durationHelp', { min: gif.min_frame_duration_ms, max: gif.max_frame_duration_ms })}>
								<TextInput id="studio-frame-duration" type="number" min={gif.min_frame_duration_ms} max={gif.max_frame_duration_ms} step={1} required bind:value={frameDuration} />
							</Field>
							{#if gifBudgetExceeded}<p class="custom-size muted" role="status">{t('imageStudio.options.gifBudget')}</p>{/if}
						{/if}
						</fieldset>
						<p class="muted">{t('imageStudio.attachmentHelp')}</p>
						{#if canMask || canMarkup}<p class="muted">{t('imageStudio.advanced.overlayHelp')}</p>{/if}
					</details>

					{#if !scope}<p role="status" class="muted">{t('imageStudio.signInHelp')}</p>
					{:else if imagesAllowed}
						{#if (modelsLoading || capabilitiesLoading || (!modelsLoaded && !modelsError)) && !capabilities}
							<div class="option-skeleton" aria-hidden="true"></div>
							<p class="sr-only" role="status">{t('imageStudio.checkingOptions')}</p>
						{:else if modelsError && !models.length}<p class="muted">{t('imageStudio.modelsRequired')}</p>
						{:else if models.length === 0}<Alert tone="warning" title={t('imageStudio.noModelsTitle')}>{t('imageStudio.noModels')}</Alert>
						{:else if readiness}<Alert tone="warning" title={t('imageStudio.notReady')}>{readiness}</Alert>
						{:else if capabilitiesError}<Alert tone="danger" title={t('imageStudio.optionsLoadFailed')}>{capabilitiesError} <Button variant="subtle" disabled={!imagesAllowed} onclick={() => imagesAllowed && chosenModel && scope && loadCapabilities(chosenModel, scope, ++capabilityRequest, true)}>{t('imageStudio.retry')}</Button></Alert>
						{:else if !variantReady}<Alert tone="warning">{t('imageStudio.variantUnavailable')}</Alert>
						{:else if !$personalWorkspace}<p role="status" class="sr-only">{t('imageStudio.ready')}</p>{/if}
					{/if}
					{#if attachmentConflict}<Alert tone="warning">{t('imageStudio.advanced.attachmentConflict')}</Alert>{/if}

					<div class="composer-actions">
						<label class="share-choice" title={t('imageStudio.gallery.shareHelp')}><input type="checkbox" bind:checked={shareOnComplete} disabled={!imagesAllowed || busy || $personalWorkspace} aria-describedby={`${uid}-share-help`} />{t('imageStudio.gallery.share')}</label>
						<span id={`${uid}-share-help`} class="sr-only">{t('imageStudio.gallery.shareHelp')}</span>
						{#if estimate}<p class="muted">{t('imageStudio.options.estimate', { tokens: estimate.tokens, cost: currency.format(estimate.usd) })}</p>{/if}
						{#if expanded}
							<Button type="submit" variant="primary" size="lg" class="composer-submit" disabled={!canSubmit || gifBudgetExceeded}>{#if submitting}<LoadingState variant="control" label={t('imageStudio.submitting')} />{:else}{t('imageStudio.createImage')}{/if}</Button>
						{/if}
					</div>
				</div>
			</form>
		</div>
	</div>
</div>

<style>
	/* The studio owns the whole workspace: no page width or padding, the composer rides the bottom edge. */
	.studio { display: flex; flex-direction: column; width: 100%; min-width: 0; min-height: calc(100dvh - var(--app-header-height)); }
	.notices { display: grid; gap: .5rem; padding: .5rem .75rem 0; }
	.notices:empty { display: none; }
	.plain-bar { display: flex; flex: 1 0 auto; align-items: flex-start; justify-content: space-between; gap: 1rem; padding: .75rem; }
	h1 { margin: 0; font-size: 1rem; font-weight: 650; color: var(--color-ink-0); }
	h2 { margin: 0; font-size: 1rem; font-weight: 650; color: var(--color-ink-0); }
	.muted { margin: 0; font-size: .75rem; color: var(--color-ink-2); overflow-wrap: anywhere; }

	.dock-slot { position: sticky; bottom: 0; z-index: 10; display: flex; justify-content: center; padding: .5rem .75rem max(.75rem, env(safe-area-inset-bottom)); pointer-events: none; }
	.dock-slot.expanded { z-index: var(--z-modal); }
	.composer-layer { display: flex; justify-content: center; width: 100%; outline: none; }
	.composer { pointer-events: auto; display: grid; gap: .625rem; box-sizing: border-box; width: min(40rem, 100%); min-width: 0; padding: .5rem; border: 1px solid var(--color-line-2); border-radius: var(--radius-xl); background: var(--color-surface-raised); box-shadow: var(--shadow-popover); container-type: inline-size; }
	.prompt-row { display: flex; align-items: center; gap: .5rem; min-width: 0; }
	.prompt-row :global(.composer-prompt) { flex: 1; min-width: 0; resize: none; }
	.dock-actions:not([hidden]) { display: flex; flex: none; gap: .375rem; }

	.expanded .composer-layer { position: fixed; inset: 0; align-items: center; padding: 1rem; pointer-events: auto; }
	.scrim { position: absolute; inset: 0; border: 0; background: var(--color-surface-scrim); cursor: default; }
	.expanded .composer { position: relative; width: min(46rem, 100%); max-height: calc(100dvh - 2rem); overflow: auto; overscroll-behavior: contain; align-content: start; grid-auto-rows: max-content; padding: 1rem; }
	.expanded .prompt-row :global(.composer-prompt) { min-height: 6.5rem; resize: vertical; }
	.composer-heading { display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
	.options:not([hidden]) { display: grid; gap: .625rem; min-width: 0; }
	@media (prefers-reduced-motion: no-preference) {
		.expanded .composer { animation: composer-rise .24s cubic-bezier(.16, 1, .3, 1); }
		.expanded .scrim { animation: scrim-in .2s ease-out; }
	}
	@keyframes composer-rise { from { opacity: .5; transform: translateY(30vh) scale(.96); } }
	@keyframes scrim-in { from { opacity: 0; } }

	.example-row, .style-presets { display: flex; flex-wrap: wrap; align-items: center; gap: .375rem; min-width: 0; }
	.chips { display: flex; flex-wrap: wrap; gap: .375rem; min-width: 0; }
	.preset, summary { min-height: 2.75rem; padding: .25rem .5rem; border-radius: var(--radius-md); border: 1px solid var(--color-line); color: var(--color-ink-1); background: var(--color-surface-base); cursor: pointer; font-size: .8125rem; }
	.preset { display: inline-flex; align-items: center; gap: .375rem; }
	.preset img { flex: none; width: 1rem; height: 1rem; border-radius: var(--radius-sm); object-fit: cover; }
	.preset:hover:not(:disabled), summary:hover { border-color: var(--color-line-2); color: var(--color-ink-0); }
	.preset:focus-visible, summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.preset[aria-pressed='true'] { border-color: var(--color-action-warm); color: var(--color-warm-text); }
	.preset:disabled { cursor: not-allowed; opacity: .55; }
	summary { width: fit-content; align-content: center; }
	.composer-options { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .5rem; min-width: 0; }
	.model-field { grid-column: 1 / -1; min-width: 0; }
	@container (min-width: 36rem) {
		.composer-options { grid-template-columns: minmax(0, 1.6fr) minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, .7fr); }
		.model-field { grid-column: auto; }
	}
	.style-note { display: flex; align-items: center; justify-content: space-between; gap: .5rem; }
	.attachment { display: flex; align-items: center; flex-wrap: wrap; gap: .75rem; }
	.attachment img { width: 3rem; height: 3rem; object-fit: cover; border-radius: var(--radius-md); }
	.attachment-meta { flex: 1; min-width: 0; }
	.attachment-name { margin: 0; font-size: .8125rem; font-weight: 500; color: var(--color-ink-0); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.attach-row { display: flex; flex-wrap: wrap; gap: .5rem; }
	.advanced-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr)); gap: .5rem; min-width: 0; margin: .5rem 0; padding: 0; border: 0; }
	.custom-size { grid-column: 1 / -1; }
	.composer-actions { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
	.composer :global(.composer-submit) { margin-inline-start: auto; }
	.share-choice { display: flex; align-items: center; gap: .375rem; min-height: 2.75rem; font-size: .8125rem; color: var(--color-ink-1); cursor: pointer; }
	.share-choice input { accent-color: var(--color-action-warm); }
	.option-skeleton { width: 60%; height: .75rem; border-radius: var(--radius-sm); background: var(--color-surface-sunken); }

	/* The docked prompt is one line: a long placeholder ends in an ellipsis instead of being cut mid-line. */
	.dock-slot:not(.expanded) .composer :global(textarea::placeholder) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	/* The header link is text; on a phone it is an icon so tabs and link share one row in every language. */
	:global(.studio-text-chat svg) { display: none; }

	/* Job tiles sit in the gallery grid; the grid gives them their ratio and size. */
	.job { container-type: inline-size; }
	.tile :global(.image-effect), .tile :global(.stage) { position: absolute; inset: 0; width: 100%; height: 100%; max-width: none !important; border-radius: inherit; }
	.tile :global(.image-effect .stage) { aspect-ratio: auto !important; }
	.tile :global(.failure) { position: absolute; inset: 0; z-index: 1; align-content: center; background: var(--color-surface-sunken); }
	.job-info { position: absolute; inset-inline: 0; bottom: 0; display: grid; justify-items: start; gap: .125rem; padding: .5rem; font-size: .75rem; color: var(--color-ink-0); background: color-mix(in oklab, var(--color-surface-canvas) 88%, transparent); max-height: 100%; overflow: auto; }
	.job-status { font-weight: 600; }
	@container (max-width: 15rem) { .job-detail { display: none; } }
	.message { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .375rem; padding: .5rem !important; font-size: .8125rem; color: var(--color-ink-1); text-align: center; }
	.message.failed strong { color: var(--color-state-danger-text); }
	.tile-failure { position: absolute; inset: 0; display: grid; place-content: center; padding: .5rem; text-align: center; font-size: .8125rem; color: var(--color-ink-2); }
	.tile-open { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0; border: 0; background: transparent; cursor: pointer; text-align: start; border-radius: inherit; }
	.tile-open:focus-visible { outline: none; box-shadow: inset 0 0 0 3px var(--color-action-warm); }
	.forget { position: absolute; z-index: 1; top: .375rem; inset-inline-end: .375rem; }
	.caption { position: absolute; inset-inline: 0; bottom: 0; display: grid; gap: .25rem; padding: 2rem .625rem .5rem; background: linear-gradient(transparent, var(--color-media-scrim)); color: var(--color-media-ink); font-size: .75rem; line-height: 1.35; overflow-wrap: anywhere; opacity: 0; transition: opacity var(--motion-duration-fast) var(--motion-ease-standard); }
	.caption-prompt { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; }
	.tile-open:hover .caption, .tile-open:focus-visible .caption, button.tile:hover .caption, button.tile:focus-visible .caption { opacity: 1; }

	@media (max-width: 767.98px) {
		.dock-slot { padding: .375rem .375rem max(.375rem, env(safe-area-inset-bottom)); }
		:global(.studio-text-chat) { min-width: 2.75rem; justify-content: center; }
		:global(.studio-text-chat svg) { display: block; }
		.text-chat-label { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
		.dock-actions:not([hidden]) :global(.btn) { padding-inline: .625rem; }
		.expanded .composer-layer { padding: 0; align-items: stretch; }
		.expanded .composer { width: 100%; height: 100dvh; max-height: 100dvh; border: 0; border-radius: 0; }
	}
	@media (min-width: 768px) {
		.preset, summary { min-height: 1.875rem; }
		@media (pointer: coarse) { .preset, summary { min-height: 2.75rem; } }
	}
	@media (prefers-reduced-motion: reduce) { .caption { transition: none; } }
</style>
