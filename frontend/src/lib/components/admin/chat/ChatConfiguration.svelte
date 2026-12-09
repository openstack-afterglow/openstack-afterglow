<script lang="ts">
	import { t } from '$lib/i18n/ns/admin-chat';
	import { t as nativeT } from '$lib/i18n/ns/native-providers';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import RichText from '$lib/i18n/RichText.svelte';
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import { invalidateChatModels } from '$lib/stores/chatModels';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import EmptyState from '$lib/components/ui/EmptyState.svelte';
	import ChatExtensionsManager from '$lib/components/chat/ChatExtensionsManager.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import Tabs from '$lib/components/ui/Tabs.svelte';
	import ModelCapabilityBadges from '$lib/components/chat/ModelCapabilityBadges.svelte';
	import type { ModelCapabilities } from '$lib/api/chatContracts';
	import { mediaGateReadiness, mediaReadyLabel } from '$lib/api/mediaReadiness';
	import { modelBillingReason } from '$lib/api/modelDomainBilling';
	import type { DomainBillingReadiness } from '$lib/api/modelCatalog';
	import { t as studioT } from '$lib/i18n/ns/chat-studio';
	import ModelMediaPricingEditor from './ModelMediaPricingEditor.svelte';
	import ModelKindEditor from './ModelKindEditor.svelte';
	import { FOLLOW_NATIVE_CATALOG_PRICES, catalogSourceUrl, type ProviderFamily, type PriceOrigin, type NativeCatalogSummary, type NativeCatalogEntry } from '$lib/api/nativeCatalog';
	import ProviderAccountsPanel from './ProviderAccountsPanel.svelte';
	import {
		MODEL_LABELS as MEDIA_LABELS, TOKEN_FIELDS, hasMediaPrices, imagePricingDraft, imagePricingError, imagePricingPayload,
		imagePricingReady, imageReadinessMessage, inputTokenOnly, knownModelKind, modelKindLabel, pricingDraft, pricingError, pricingPayload,
		pricingEquals, type ImagePricingDraft, type ImagePricingReadiness, type ModelKind, type MediaPricing, type PricingDraft
	} from './modelPricing';
	import { t as commonT } from '$lib/i18n/ns/common';
	import { compileRegexSearch } from '$lib/utils/regexSearch';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';

	let { section = 'providers' }: { section?: 'providers' | 'models' | 'tools' } = $props();

	interface Provider {
		id: number;
		name: string;
		provider_type: string;
		api_provider: string;
		sort_order: number;
		api_base: string | null;
		auth_mode?: 'api_key' | 'chatgpt_device' | 'anthropic_subscription';
		selection_policy?: 'priority' | 'weighted' | 'explicit';
		selected_credential_id?: number | null;
		has_credentials?: boolean;
		auth_status?: 'disconnected' | 'configured' | 'reauth_required';
		auth_expires_at?: string | null;
		has_api_key: boolean;
		provider_family?: ProviderFamily;
		is_active: boolean;
		margin_multiplier: number;
		billing_capability?: 'openrouter_key' | 'deepseek_balance' | 'openai_admin_usage' | 'anthropic_admin_usage' | null;
		has_billing_admin_key?: boolean;
	}

	interface ProviderBillingBalance {
		currency: string;
		total: string;
		granted: string;
		purchased: string;
	}

	interface ProviderBillingPeriods {
		daily: string;
		weekly: string;
		monthly: string;
		total: string;
	}

	interface ProviderBillingLocalUsage {
		currency: 'USD';
		requests: ProviderBillingPeriods;
		tokens: ProviderBillingPeriods;
		raw_cost: ProviderBillingPeriods;
	}

	interface ProviderBillingOptionalPeriods {
		daily: string | null;
		weekly: string | null;
		monthly: string | null;
		total: string | null;
	}

	interface ProviderBillingProviderUsage {
		source: 'openai_admin_usage' | 'anthropic_admin_usage';
		currency: 'USD';
		cost: ProviderBillingOptionalPeriods | null;
		requests: ProviderBillingOptionalPeriods | null;
		tokens: ProviderBillingOptionalPeriods | null;
	}

	interface ProviderBilling {
		provider_id: number;
		provider_name: string;
		provider_type: string;
		capability: 'openrouter_key' | 'deepseek_balance' | 'openai_admin_usage' | 'anthropic_admin_usage' | null;
		status: 'available' | 'unavailable' | 'unsupported';
		reason: string | null;
		fetched_at: string;
		billing_url: string | null;
		usage_url: string | null;
		has_billing_admin_key: boolean;
		local_usage: ProviderBillingLocalUsage;
		provider_usage: ProviderBillingProviderUsage | null;
		is_available: boolean | null;
		is_free_tier: boolean | null;
		limit: string | null;
		remaining: string | null;
		usage_total: string | null;
		usage_daily: string | null;
		usage_weekly: string | null;
		usage_monthly: string | null;
		balances: ProviderBillingBalance[];
	}

	type ProviderCreditState =
		| { kind: 'account_balance'; balances: ProviderBillingBalance[]; isAvailable: boolean | null }
		| { kind: 'api_key_limit'; limit: string | null; remaining: string | null; isFreeTier: boolean | null }
		| { kind: 'unavailable'; message: string }
		| { kind: 'unsupported'; message: string };

	interface ProviderChoice {
		value: string;
		label: string;
		providerType: string;
		authMode: 'api_key' | 'chatgpt_device' | 'anthropic_subscription';
	}

	// Form selection values are UI-only. Provider type and authentication mode are sent explicitly.
	let PROVIDER_TYPES: ProviderChoice[] = $derived([
		{ value: 'openai', label: 'OpenAI API', providerType: 'openai', authMode: 'api_key' },
		{ value: 'anthropic', label: 'Claude API', providerType: 'anthropic', authMode: 'api_key' },
		{ value: 'gemini', label: 'Google Gemini (AI Studio)', providerType: 'gemini', authMode: 'api_key' },
		{ value: 'perplexity', label: 'Perplexity (Agent API · Router · Sonar)', providerType: 'perplexity', authMode: 'api_key' },
		{ value: 'chatgpt-subscription', label: t('configuration.chatgptSubscriptionExperimental'), providerType: 'chatgpt', authMode: 'chatgpt_device' },
		{ value: 'claude-subscription', label: t('configuration.claudeSubscriptionExperimental'), providerType: 'anthropic', authMode: 'anthropic_subscription' },
		{ value: 'openai-compatible', label: nativeT('compatible.openai'), providerType: 'openai', authMode: 'api_key' },
		{ value: 'anthropic-compatible', label: nativeT('compatible.anthropic'), providerType: 'anthropic', authMode: 'api_key' }
	]);
	function effectiveMediaPricing(model: Model): MediaPricing | null | undefined {
		// Older DTOs omit this field; an explicit null in a current DTO is authoritative.
		return model.effective_media_pricing === undefined ? model.media_pricing : model.effective_media_pricing;
	}
	function mediaPriceSummary(pricing: MediaPricing | null | undefined): string {
		const rates = Object.entries(pricing ?? {}).filter(([key, value]) => key !== 'billing_basis' && key !== 'override_mode' && key !== 'token_rates' && key !== 'image_variants' && typeof value === 'string')
			.map(([key, value]) => `${key === 'reservation_usd' ? t('pricing.reservationCap') : key}: ${displayPrice(String(value))}`);
		const variants = Object.entries(pricing?.image_variants ?? {}).map(([name, price]) => t('configuration.usdImageAlternate', { v0: name, v1: displayPrice(price) }));
		const tokens = Object.entries(pricing?.token_rates ?? {}).flatMap(([modality, values]) => Object.entries(values).map(([key, value]) => `${modality === 'image' ? t('configuration.image') : modality === 'audio' ? t('pricing.audio') : modality} ${TOKEN_FIELDS.find((field) => field.key === key)?.label ?? key}: ${displayPrice(String(value))} ${t('configuration.usd1mTokens')}`));
		return [...rates, ...variants, ...tokens, ...(!hasMediaPrices(pricing) ? [t('configuration.rateUnset')] : [])].join(' · ');
	}
	function registryFeatures(kind: ModelKind | undefined): string[] {
		switch (kind) {
			case 'decision': return ['decisions'];
			case 'embedding': return ['embeddings'];
			case 'image': return ['image_output'];
			case 'stt': return ['audio_input'];
			case 'realtime': return ['audio_input', 'audio_output'];
			default: return ['audio_output'];
		}
	}
	function mediaBlockReason(model: Model): string | null {
		for (const feature of registryFeatures(model.model_kind)) {
			const reason = mediaGateReadiness(model.effective_capabilities?.feature_gates?.[feature]);
			if (reason) return reason;
		}
		return null;
	}
	function mediaCapability(model: Model): string {
		const features = registryFeatures(model.model_kind);
		const names: Record<string, string> = { decisions: t('configuration.decision'), embeddings: t('configuration.embedding'), image_output: t('configuration.imageOutput'), audio_input: t('configuration.audioInput'), audio_output: t('configuration.audioOutput') };
		const priced = features.every((feature) => model.effective_capabilities?.feature_gates?.[feature]?.pricing_available === true);
		return `${features.map((feature) => names[feature]).join('·')} · ${priced ? t('configuration.rateShownForThisCapability') : t('configuration.rateUnverifiedForThisCapability')}`;
	}




	interface Model {
		id: number;
		provider_id: number;
		sort_order: number;
		model_name: string;
		api_model_name?: string;
		api_provider: string;
		display_name: string | null;
		is_active: boolean;
		image_pricing_readiness?: ImagePricingReadiness | null;
		model_kind?: ModelKind;
		media_pricing?: MediaPricing | null;
		effective_media_pricing?: MediaPricing | null;
		is_title_model?: boolean;
		is_memory_model?: boolean;
		recommend_rank?: number | null;
		is_default_chat?: boolean;
		fallback_group?: string | null;
		input_price_per_million: string | null;
		output_price_per_million: string | null;
		effective_input_price_per_million: string | null;
		effective_output_price_per_million: string | null;
		effective_price_source: string | null;
		cache_read_price_per_million?: string | null;
		cache_write_price_per_million?: string | null;
		cache_write_1h_price_per_million?: string | null;
		effective_cache_read_price_per_million?: string | null;
		effective_cache_write_price_per_million?: string | null;
		effective_cache_write_1h_price_per_million?: string | null;
		price_source?: string | null;
		provider_family?: ProviderFamily;
		price_origin?: PriceOrigin;
		catalog_version?: string | null;
		catalog_entry?: (NativeCatalogSummary & Partial<Pick<NativeCatalogEntry, 'media_pricing' | 'token_pricing' | 'input_modalities' | 'output_modalities'>>) | null;
		capabilities?: ModelCapabilities | null;
		effective_capabilities?: ModelCapabilities | null;
		capability_source?: string | null;
		effective_capability_source?: string | null;
		/** Lumen 0.6.21+: whether domain-billed dashboard chat can admit this text model. */
		domain_billing?: DomainBillingReadiness | null;
	}

	type CachePriceKey =
		| 'cache_read_price_per_million'
		| 'cache_write_price_per_million'
		| 'cache_write_1h_price_per_million';
	type CachePriceInputs = Record<CachePriceKey, string>;
	type CachePriceErrors = Partial<Record<CachePriceKey, string>>;
	type CachePriceValues = Record<CachePriceKey, string | null>;

	// Cache prices are optional and independent of each other and of text input/output rates.
	let CACHE_PRICE_FIELDS: { key: CachePriceKey; label: string; slug: string }[] = $derived([
		{ key: 'cache_read_price_per_million', label: t('configuration.cacheRead'), slug: 'read' },
		{ key: 'cache_write_price_per_million', label: nativeT('price.cacheWrite'), slug: 'write-5m' },
		{ key: 'cache_write_1h_price_per_million', label: nativeT('price.cacheWriteLong'), slug: 'write-1h' }
	]);
	// Plain non-negative decimal; rejects exponent, hex, sign, Infinity/NaN. Lumen owns precision.
	const CACHE_PRICE_PATTERN = /^\d+(?:\.\d+)?$/;
	let CACHE_PRICE_ERROR = $derived(t('configuration.enterANumberGreaterThanOrEqualTo0'));

	function emptyCachePriceInputs(): CachePriceInputs {
		return {
			cache_read_price_per_million: '',
			cache_write_price_per_million: '',
			cache_write_1h_price_per_million: ''
		};
	}

	// Any all-zero decimal, including Python Decimal's scientific zero ("0E-10") that Lumen
	// serializes for a stored 0. Requires a zero digit so "", "." or "E5" never match.
	const ZERO_DECIMAL_PATTERN = /^[+-]?(?:0+(?:\.0*)?|\.0+)(?:E[+-]?\d+)?$/i;

	/** Only zero is emitted in scientific form, so a zero-only rule suffices; never float-converted. */
	function normalizeDecimalString(price: string): string {
		if (ZERO_DECIMAL_PATTERN.test(price.trim())) return '0';
		return formatPricePerMillion(price);
	}

	function cachePriceInputsFrom(model: Model): CachePriceInputs {
		// Strip storage trailing zeros ("0.3000000000" → "0.3", "0E-10" → "0") for readability; same decimal value.
		const prefill = (price: string | null | undefined) =>
			price === null || price === undefined || price === '' ? '' : normalizeDecimalString(price);
		return {
			cache_read_price_per_million: prefill(model.cache_read_price_per_million),
			cache_write_price_per_million: prefill(model.cache_write_price_per_million),
			cache_write_1h_price_per_million: prefill(model.cache_write_1h_price_per_million)
		};
	}

	function cachePriceError(raw: string): string | undefined {
		const value = raw.trim();
		if (!value || CACHE_PRICE_PATTERN.test(value)) return undefined;
		return CACHE_PRICE_ERROR;
	}

	/** Blank → null (unset / clear). The trimmed string is forwarded as-is, never float round-tripped. */
	function parseCachePrices(inputs: CachePriceInputs): { values: CachePriceValues; errors: CachePriceErrors } {
		const values = {} as CachePriceValues;
		const errors: CachePriceErrors = {};
		for (const { key } of CACHE_PRICE_FIELDS) {
			const message = cachePriceError(inputs[key]);
			if (message) errors[key] = message;
			values[key] = inputs[key].trim() || null;
		}
		return { values, errors };
	}

	/**
	 * Edit form: only keys whose trimmed input differs from the prefill. A value sets it, a blank
	 * clears a previously set price with null. Untouched keys are neither validated nor sent.
	 */
	function changedCachePrices(
		inputs: CachePriceInputs,
		baseline: CachePriceInputs
	): { values: Partial<CachePriceValues>; errors: CachePriceErrors } {
		const values: Partial<CachePriceValues> = {};
		const errors: CachePriceErrors = {};
		for (const { key } of CACHE_PRICE_FIELDS) {
			const value = inputs[key].trim();
			if (value === baseline[key]) continue;
			const message = cachePriceError(value);
			if (message) errors[key] = message;
			values[key] = value || null;
		}
		return { values, errors };
	}

	/** Once a field shows an error, re-check it while the admin corrects it. */
	function recheckCachePrice(errors: CachePriceErrors, key: CachePriceKey, raw: string): CachePriceErrors {
		if (!errors[key]) return errors;
		const next = { ...errors };
		const message = cachePriceError(raw);
		if (message) next[key] = message;
		else delete next[key];
		return next;
	}

	function presentCachePrices(values: CachePriceValues): Partial<CachePriceValues> {
		return Object.fromEntries(Object.entries(values).filter(([, value]) => value !== null));
	}

	function formatCachePrice(price: string | null | undefined): string {
		if (price === null || price === undefined || price === '') return t('configuration.unset');
		return displayPrice(price);
	}

	function cachePriceState(model: Model): 'none' | 'partial' | 'all' {
		const set = CACHE_PRICE_FIELDS.filter(({ key }) => (model[`effective_${key}` as keyof Model] ?? model[key]) != null && (model[`effective_${key}` as keyof Model] ?? model[key]) !== '').length;
		if (set === 0) return 'none';
		return set === CACHE_PRICE_FIELDS.length ? 'all' : 'partial';
	}

	// A Lumen that predates cache pricing omits the keys entirely; null means an admin cleared the price.
	function cachePricingSupported(model: Model): boolean {
		return CACHE_PRICE_FIELDS.some(({ key }) => key in model);
	}

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	let providers = $state<Provider[]>([]);
	let accountPanels = $state<Record<number, { show: () => void } | undefined>>({});
	let accountScopeGeneration = 0;
	let registryScopeRevision = $state(0);
	let accountScopeIdentity = '';
	let models = $state<Model[]>([]);
	let recommendationDrafts = $state<Record<number, { rank: string; fallbackGroup: string }>>({});
	let defaultChatModelId = $state<number | null>(null);
	let recommendationSaving = $state(false);
	// An empty list cannot tell the Lumen version apart, so the create form keeps its cache inputs then.
	const cachePricingAvailable = $derived(models.length === 0 || models.some(cachePricingSupported));
	let loading = $state(true);
	let loadGeneration = 0;
	let error = $state('');
	let billingByProvider = $state<Record<number, ProviderBilling>>({});
	let billingLoading = $state(false);
	let billingError = $state('');
	let billingRequestGeneration = 0;
	let billingKeyModalOpen = $state(false);
	let billingKeyProvider = $state<Provider | null>(null);
	let billingAdminKey = $state('');
	let billingKeyBusy = $state(false);

	let pName = $state('');
	let pType = $state('openai');
	let pApiBase = $state('');
	let pApiKey = $state('');
	let addingProvider = $state(false);
	let pApiProvider = $state('openai');
	let pSortOrder = $state('0');
	let providerCreateAttempted = $state(false);
	let providerCreateError = $state('');
	let editingProvider = $state<Provider | null>(null);
	let editProviderName = $state('');
	let editApiProvider = $state('');
	let editProviderOrder = $state('0');
	let editApiBase = $state('');
	let providerEditAttempted = $state(false);
	let providerSaving = $state(false);
	let providerEditError = $state('');
	const ORDER_HELP = $derived(t('pricing.orderHelp'));
	const QUALIFIER_HELP = $derived(t('pricing.qualifierHelp'));
	function orderError(value: string): string | undefined {
		return /^\d+$/.test(value.trim()) && Number(value.trim()) <= 2147483647
			? undefined : t('pricing.orderError');
	}
	function qualifierError(value: string): string | undefined {
		return /^[a-z][a-z0-9_-]{0,39}$/.test(value.trim())
			? undefined : t('pricing.qualifierError');
	}
	function metadataSaveError(e: unknown): string {
		return e instanceof ApiError ? t('pricing.saveStatusError', { status: e.status }) : t('pricing.saveError');
	}
	const selectedProviderChoice = $derived(PROVIDER_TYPES.find((choice) => choice.value === pType) ?? PROVIDER_TYPES[0]!);
	const isSubscriptionChoice = $derived(selectedProviderChoice.authMode !== 'api_key');
	const isCompatibleChoice = $derived(pType.endsWith('-compatible'));
	function compatibleBaseError(value: string, protocol: string): string | undefined {
		try {
			const url = new URL(value.trim());
			const officialHosts = protocol === 'openai' ? ['api.openai.com'] : ['api.anthropic.com'];
			if (url.protocol === 'https:' && !url.username && !url.password && !url.search && !url.hash && !officialHosts.includes(url.hostname.toLowerCase())) return;
		} catch { /* The field reports malformed and missing URLs identically. */ }
		return nativeT('compatible.baseError');
	}
	function compatibleProvider(providerId: number | ''): boolean {
		return providers.find((provider) => provider.id === providerId)?.provider_family === 'compatible';
	}
	function requiredManualRates(kind: ModelKind | '', input: string, output: string, pricing: ReturnType<typeof pricingDraft>): boolean {
		if (kind === 'text') return input.trim() !== '' && output.trim() !== '';
		if (inputTokenOnly(kind)) return input.trim() !== '';
		return Boolean(kind && hasMediaPrices(pricingPayload(kind, pricing)));
	}


	let mProviderId = $state<number | ''>('');
	let mName = $state('');
	let mDisplay = $state('');
	let mKind = $state<ModelKind>('text');
	let mInputPrice = $state('');
	let mOutputPrice = $state('');
	let mPricing = $state(pricingDraft());
	let mImagePricing = $state(imagePricingDraft());
	let mCachePrices = $state<CachePriceInputs>(emptyCachePriceInputs());
	let mCacheErrors = $state<CachePriceErrors>({});
	let addingModel = $state(false);
	let creationOpen = $state(false);
	let creationMethod = $state<'discover' | 'manual'>('discover');
	let manualPricingAttempted = $state(false);
	let creationGeneration = 0;
	let manualOutcomeUnknown = $state(false);
	let uncertainRegistrations = $state<Record<string, boolean>>({});
	function registrationUncertain(providerId: number | '', name: string): boolean {
		return Boolean(uncertainRegistrations[JSON.stringify([providerId, name.trim()])]);
	}

	function resetManualDraft() {
		++creationGeneration;
		mName = ''; mDisplay = ''; mKind = 'text'; mInputPrice = ''; mOutputPrice = '';
		manualPricingAttempted = false;
		mPricing = pricingDraft(); mCachePrices = emptyCachePriceInputs(); mCacheErrors = {};
		mImagePricing = imagePricingDraft();
		manualOutcomeUnknown = false;
		addingModel = false;
	}

	function resetCreation() {
		creationOpen = false;
		creationMethod = 'discover';
		mProviderId = '';
		resetManualDraft();
		resetDiscovery();
	}

	async function openCreation() {
		resetCreation();
		const generation = creationGeneration;
		const scope = accountScopeGeneration;
		// Reopening after an uncertain write reconciles only confirmed rows; absence never permits replay.
		if (Object.keys(uncertainRegistrations).length) await load();
		if (destroyed || generation !== creationGeneration || scope !== accountScopeGeneration || error) return;
		mProviderId = providers.length === 1 ? providers[0].id : '';
		creationOpen = true;
	}

	function closeCreation() {
		if (!creationBusy) resetCreation();
	}

	function changeCreationProvider() {
		resetManualDraft();
		resetDiscovery();
	}

	function changeCreationMethod(method: 'discover' | 'manual') {
		if (creationBusy || creationMethod === method) return;
		resetManualDraft();
		resetDiscovery();
		creationMethod = method;
	}

	let editingPrice = $state<Model | null>(null);
	let editInputPrice = $state('');
	let editOutputPrice = $state('');
	let editCachePrices = $state<CachePriceInputs>(emptyCachePriceInputs());
	let editCacheErrors = $state<CachePriceErrors>({});
	let editPricing = $state(pricingDraft());
	let editImagePricing = $state(imagePricingDraft());
	let priceSaving = $state(false);
	let priceScopeToken: string | undefined;
	let priceScopeProjectId: string | undefined;
	let priceScopeGeneration = 0;
	let followPriceUnknown = $state(false);
	let editingCapabilities = $state<Model | null>(null);
	let editingKind = $state<Model | null>(null);
	let capVision = $state(false);
	let capReasoning = $state(false);
	let capToolCall = $state(false);
	let capAttachment = $state(false);
	let capDecisions = $state(false);
	let capScopeGeneration = 0;
	let capContextLimit = $state('');
	let capSuggestedInputLimit = $state<number | null>(null);
	let capSaving = $state(false);
	let capError = $state('');
	let draggedModelId = $state<number | null>(null);
	let modelDropTarget = $state<{ id: number; edge: 'before' | 'after' } | null>(null);
	let modelDragAllowedId: number | null = null;
	let modelOrderGeneration = 0;
	let modelOrderRevision = 0;
	const pendingModelOrders = new Map<number, number[]>();
	const savedModelOrders = new Map<number, Model[]>();
	let modelOrderSaveTask: Promise<void> | null = null;
	let modelOrderRecovering = $state(false);
	let modelOrderStatus = $state('');
	let modelOrderSaving = $state(false);
	let modelOrderSaveError = $state('');


	// 등록된 모델 일괄 선택/삭제
	let selectedModelIds = $state<Record<number, boolean>>({});
	let deletingBulk = $state(false);
	// 등록된 모델은 AI 프로바이더 탭으로 나누고, 모델 종류는 토글 칩으로 보이거나 숨긴다.
	let registeredProviderId = $state('');
	const providerTabStorageKey = 'afterglow.admin.models.providerTab';
	const hiddenKindsStorageKey = 'afterglow.admin.models.hiddenKinds';
	const providerTabListId = 'registered-model-providers';
	const modelKindOrder = [...Object.keys(MEDIA_LABELS) as ModelKind[], 'unknown'] as const;
	type ModelKindTab = (typeof modelKindOrder)[number];
	let hiddenKinds = $state<ModelKindTab[]>([]);

	onMount(() => {
		if (section !== 'models') return;
		try {
			registeredProviderId = localStorage.getItem(providerTabStorageKey) ?? '';
			const stored = JSON.parse(localStorage.getItem(hiddenKindsStorageKey) ?? '[]');
			if (Array.isArray(stored)) hiddenKinds = modelKindOrder.filter((kind) => stored.includes(kind));
		} catch { /* Storage is optional. */ }
	});

	function registeredModelKind(model: Model): ModelKindTab {
		return knownModelKind(model.model_kind ?? 'text') ?? 'unknown';
	}

	const registeredProviderTabs = $derived(providers.filter((provider) => models.some((model) => model.provider_id === provider.id)).map((provider) => ({
		value: String(provider.id),
		label: provider.name,
		panelId: `${providerTabListId}-${provider.id}-panel`,
		disabled: deletingBulk || modelOrderSaving
	})));
	const activeProviderTab = $derived(
		registeredProviderTabs.find((tab) => tab.value === registeredProviderId)?.value ?? registeredProviderTabs[0]?.value
	);
	const providerModels = $derived(models.filter((model) => String(model.provider_id) === activeProviderTab));
	const providerKindCounts = $derived.by(() => {
		const counts = new Map<ModelKindTab, number>();
		for (const model of providerModels) {
			const kind = registeredModelKind(model);
			counts.set(kind, (counts.get(kind) ?? 0) + 1);
		}
		return counts;
	});
	const providerKindChips = $derived(modelKindOrder.filter((kind) => providerKindCounts.has(kind)));
	const visibleModels = $derived(providerModels.filter((model) => !hiddenKinds.includes(registeredModelKind(model))));
	const visibleModelsByProvider = $derived.by(() => {
		const groups = new Map<number, Model[]>();
		for (const model of visibleModels) {
			const group = groups.get(model.provider_id);
			if (group) group.push(model);
			else groups.set(model.provider_id, [model]);
		}
		return groups;
	});
	const selectedVisibleIds = $derived(visibleModels.filter((model) => selectedModelIds[model.id]).map((model) => model.id));
	const selectedCount = $derived(selectedVisibleIds.length);
	const allModelsSelected = $derived(visibleModels.length > 0 && selectedCount === visibleModels.length);
	const modelOrderBusy = $derived(loading || modelOrderRecovering || deletingBulk);
	function resetRegisteredSelection() {
		selectedModelIds = {};
		resetModelDrag();
	}
	function selectRegisteredProvider(providerId: string) {
		if (providerId === activeProviderTab || deletingBulk || modelOrderSaving) return;
		resetRegisteredSelection();
		registeredProviderId = providerId;
		try {
			localStorage.setItem(providerTabStorageKey, providerId);
		} catch { /* Storage is optional. */ }
	}
	function toggleModelKind(kind: ModelKindTab) {
		if (deletingBulk || modelOrderSaving) return;
		hiddenKinds = hiddenKinds.includes(kind) ? hiddenKinds.filter((value) => value !== kind) : [...hiddenKinds, kind];
		resetRegisteredSelection();
		try {
			localStorage.setItem(hiddenKindsStorageKey, JSON.stringify(hiddenKinds));
		} catch { /* Storage is optional. */ }
	}

	// Discovery is advisory: only administrator-entered price pairs can authorize activation.
	interface DiscoveryCandidate {
		id: string;
		display_name?: string | null;
		purpose?: 'chat' | 'non_chat' | 'unknown';
		model_kind?: ModelKind | null;
		generation_methods?: string[];
		input_token_limit?: number | null;
		output_token_limit?: number | null;
		provider_family?: ProviderFamily;
		requires_manual_pricing?: boolean;
		catalog_entry?: NativeCatalogEntry | null;
	}
	interface DiscoveryResult {
		provider_id: number;
		fetched_at: string;
		live_status: 'success' | 'empty' | 'unsupported' | 'error';
		complete: boolean;
		error: { code: string; message: string; retryable: boolean } | null;
		candidates: DiscoveryCandidate[];
		models: string[];
		source: 'api' | 'catalog' | 'none';
	}
	interface RegistrationEntry {
		name: string;
		modelName: string;
		displayName: string;
		kind: ModelKind | '';
		inputPrice: string;
		outputPrice: string;
		inputTokenLimit: number | null;
		outputTokenLimit: number | null;
		purpose: 'chat' | 'non_chat' | 'unknown';
		catalogEntry: NativeCatalogEntry | null;
		mediaPricing: PricingDraft;
		imagePricing: ImagePricingDraft;
		cachePrices: CachePriceInputs;
	}
	interface RegistrationReview {
		providerId: number;
		providerName: string;
		entries: RegistrationEntry[];
		token: string | undefined;
		projectId: string | undefined;
	}
	let discoverId = $state<number | null>(null);
	let discovery = $state<DiscoveryResult | null>(null);
	let discoveryError = $state('');
	let availFilter = $state('');
	let selectedAvail = $state<Record<string, boolean>>({});
	let discovering = $state(false);
	let registeringBulk = $state(false);
	const creationBusy = $derived(addingModel || registeringBulk);
	let registrationReview = $state<RegistrationReview | null>(null);
	let registrationOutcomes = $state<Record<string, 'pending' | 'success' | 'failed' | 'unknown'>>({});
	// Image registrations Lumen reported as not executable stay inactive with this guidance.
	let activationHeld = $state<Record<string, { message: string; unsupported: string[] }>>({});
	let registrationMode = $state<'inactive' | 'active' | null>(null);
	let discoveryGeneration = 0;
	let registrationGeneration = 0;
	let discoveryScopeToken: string | undefined;
	let discoveryScopeProjectId: string | undefined;
	let destroyed = false;

	function resetDiscovery() {
		++discoveryGeneration;
		++registrationGeneration;
		discoverId = null;
		discovery = null;
		discoveryError = '';
		availFilter = '';
		availableView.reset();
		selectedAvail = {};
		discovering = false;
		registeringBulk = false;
		registrationReview = null;
		registrationOutcomes = {};
		activationHeld = {};
		registrationMode = null;
	}

	function discoveryIsCurrent(generation: number, providerId: number, requestToken: string | undefined, requestProjectId: string | undefined) {
		return !destroyed && creationOpen && creationMethod === 'discover' && generation === discoveryGeneration && discoverId === providerId && mProviderId === providerId && token === requestToken && projectId === requestProjectId;
	}

	function registrationIsCurrent(generation: number, review: RegistrationReview) {
		return !destroyed && creationOpen && creationMethod === 'discover' && generation === registrationGeneration && discoverId === review.providerId && mProviderId === review.providerId && token === review.token && projectId === review.projectId;
	}

	function cleanShortModelName(name: string): string {
		if (!name) return '';
		let s = name.trim();
		for (const prefix of ['perplexity/', 'gemini/']) {
			while (s.startsWith(prefix)) {
				const rest = s.slice(prefix.length);
				if (!rest) break;
				s = rest;
			}
		}
		return s;
	}

	function publicModelName(model: Model): string {
		const raw = model.api_model_name || model.model_name;
		if (
			raw.startsWith('perplexity/perplexity/') ||
			raw.startsWith('gemini/gemini/') ||
			raw.startsWith('gemini/gemini-') ||
			(providerType(model.provider_id) === 'gemini' && raw.startsWith('gemini/'))
		) {
			return cleanShortModelName(raw);
		}
		return raw;
	}

	function displayModelTitle(model: Model): string {
		if (
			model.display_name &&
			model.display_name !== model.model_name &&
			!model.display_name.startsWith('perplexity/perplexity/') &&
			!model.display_name.startsWith('gemini/gemini-') &&
			!(providerType(model.provider_id) === 'gemini' && model.display_name.startsWith('gemini/'))
		) {
			return cleanShortModelName(model.display_name);
		}
		return cleanShortModelName(publicModelName(model));
	}

	function registeredNames(providerId: number): Set<string> {
		return new Set(
			models
				.filter((m) => m.provider_id === providerId)
				.flatMap((m) => [m.model_name, publicModelName(m), cleanShortModelName(m.model_name)])
		);
	}

	const compiledAvailFilter = $derived(compileRegexSearch(availFilter));
	const availableCandidates = $derived.by(() => {
		if (discoverId === null || !discovery || discovery.live_status === 'error') return [];
		const reg = registeredNames(discoverId);
		return discovery.candidates.filter((candidate) =>
			!reg.has(candidate.id) && !registrationUncertain(discoverId ?? '', candidate.id) &&
			!['success', 'unknown'].includes(registrationOutcomes[candidate.id])
		);
	});
	const availableView = createTableView({
		rows: () => availableCandidates,
		search: () => availFilter,
		searchable: (candidate) => [candidate.id, candidate.display_name ?? ''],
		columns: () => [{
			key: 'kind',
			label: t('pricing.candidateKindFilter'),
			value: (candidate) => knownModelKind(candidate.model_kind) ?? (candidate.model_kind == null && candidate.purpose === 'chat' ? 'text' : 'unknown'),
			format: (value) => modelKindLabel(value),
			sortable: false,
			filterMode: 'single',
		}]
	});
	const filteredAvailable = $derived(availableView.rows);
	let previousAvailableKind = '';
	$effect(() => {
		const selectedKind = availableView.selected('kind').join(',');
		if (selectedKind !== previousAvailableKind) {
			previousAvailableKind = selectedKind;
			untrack(() => { selectedAvail = {}; });
		}
	});

	function matchingReviewCatalog(entry: RegistrationEntry): boolean {
		return entry.catalogEntry?.kind === entry.kind && entry.modelName.trim() === entry.name;
	}

	function reviewPriceError(entry: RegistrationEntry): string | undefined {
		if (registrationUncertain(registrationReview?.providerId ?? '', entry.modelName)) return t('configuration.registrationOutcomeUnknown');
		if (!entry.modelName.trim()) return t('configuration.enterAProviderAndModelName');
		if (entry.kind === 'image') {
			const id = registrationReview?.providerId;
			return imagePricingError(entry.imagePricing, matchingReviewCatalog(entry), id !== undefined ? providerType(id) : undefined);
		}
		const mediaError = pricingError(entry.kind || 'text', entry.mediaPricing);
		if (mediaError) return mediaError;
		if (!inputTokenOnly(entry.kind) && Object.keys(parseCachePrices(entry.cachePrices).errors).length) return CACHE_PRICE_ERROR;
		if (!entry.kind) return t('pricing.kindRequired');
		if (entry.kind === 'decision' && !decisionProviderSupported(registrationReview?.providerId ?? '')) return t('pricing.decisionProviderRequired');
		if (compatibleProvider(registrationReview?.providerId ?? '') && !requiredManualRates(entry.kind, entry.inputPrice, entry.outputPrice, entry.mediaPricing)) return nativeT('compatible.requiredRates');
		const input = entry.inputPrice.trim();
		const output = inputTokenOnly(entry.kind) ? '' : entry.outputPrice.trim();
		if (!input && !output) return undefined;
		if ([input, output].some((value) => value && !CACHE_PRICE_PATTERN.test(value))) return t('pricing.reviewRateError');
		return undefined;
	}

	function catalogCanPrice(entry: RegistrationEntry): boolean {
		const catalog = entry.catalogEntry;
		if (!catalog || !matchingReviewCatalog(entry)) return false;
		return entry.kind === 'text' ? catalog.token_pricing?.input != null && catalog.token_pricing?.output != null
			: inputTokenOnly(entry.kind) ? catalog.token_pricing?.input != null : hasMediaPrices(catalog.media_pricing);
	}
	function reviewCanActivate(review: RegistrationReview): boolean {
		return review.entries.filter((entry) => registrationOutcomes[entry.name] !== 'success' && registrationOutcomes[entry.name] !== 'unknown')
			.every((entry) => !reviewPriceError(entry) && (entry.kind === 'image'
				? imagePricingReady(entry.imagePricing, matchingReviewCatalog(entry))
				: requiredManualRates(entry.kind, entry.inputPrice, entry.outputPrice, entry.mediaPricing)
					|| (!compatibleProvider(review.providerId) && catalogCanPrice(entry))));
	}

	function formatBillingAmount(value: string | null): string {
		if (value === null) return '—';
		return Number(value).toLocaleString(intlLocale(), { maximumFractionDigits: 6 });
	}

	function billingFailureLabel(reason: string | null): string {
		if (reason === 'credential_not_configured') return t('configuration.noApiKeyConfigured');
		if (reason === 'credential_unavailable') return t('configuration.couldNotDecryptTheSavedApiKey');
		if (reason === 'admin_credential_not_configured') return t('configuration.setAnAdminKeyForOrganizationUsageLookup');
		if (reason === 'admin_credential_unavailable') return t('configuration.couldNotDecryptTheSavedAdminKeySetThe');
		if (reason === 'admin_credential_rejected') return t('configuration.theProviderRejectedTheAdminKeyCheckItsOrganization');
		if (reason === 'provider_authorization_failed') return t('configuration.theProviderDeniedBillingLookupForThisApiKey');
		if (reason === 'provider_request_failed') return t('configuration.theProviderUsageApiRequestFailed');
		return t('configuration.couldNotConnectToTheProviderUsageApi');
	}

	function unsupportedCreditLabel(providerType: string): string {
		const normalized = providerType.toLowerCase();
		if (normalized === 'openai') {
			return t('configuration.theOfficialOpenaiApiProvidesOnlyOrganizationCostsAnd');
		}
		if (normalized === 'anthropic') {
			return t('configuration.theOfficialAnthropicApiProvidesOnlyOrganizationCostsAnd');
		}
		if (normalized === 'gemini') {
			return t('configuration.geminiPrepaidBalancesAndTransactionsAreAvailableOnlyIn');
		}
		if (normalized === 'perplexity') {
			return t('configuration.thePerplexityEnterpriseComputerAnalyticsApiProvidesComputerProduct');
		}
		return t('configuration.thisProviderHasNoOfficialEndpointForLookingUp');
	}

	function providerCreditState(billing: ProviderBilling): ProviderCreditState {
		if (billing.capability === 'deepseek_balance') {
			if (billing.status !== 'available') {
				return { kind: 'unavailable', message: billingFailureLabel(billing.reason) };
			}
			return { kind: 'account_balance', balances: billing.balances, isAvailable: billing.is_available };
		}
		if (billing.capability === 'openrouter_key') {
			if (billing.status !== 'available') {
				return { kind: 'unavailable', message: billingFailureLabel(billing.reason) };
			}
			return {
				kind: 'api_key_limit',
				limit: billing.limit,
				remaining: billing.remaining,
				isFreeTier: billing.is_free_tier
			};
		}
		return { kind: 'unsupported', message: unsupportedCreditLabel(billing.provider_type) };
	}

	function availableBillingLabel(capability: ProviderBilling['capability']): string {
		if (capability === 'openai_admin_usage' || capability === 'anthropic_admin_usage') return t('configuration.organizationUsageIntegration');
		if (capability === 'deepseek_balance') return t('configuration.accountBalanceIntegration');
		if (capability === 'openrouter_key') return t('configuration.apiKeyLimitIntegration');
		return t('configuration.providerLookupIntegration');
	}

	function safeExternalUrl(value: string | null): string | undefined {
		if (!value) return undefined;
		try {
			const parsed = new URL(value);
			return parsed.protocol === 'https:' ? parsed.toString() : undefined;
		} catch {
			return undefined;
		}
	}

	function supportsBillingAdminKey(provider: Provider): boolean {
		if (providerAuthMode(provider) !== 'api_key' || !['openai', 'anthropic'].includes(provider.provider_type)) return false;
		if (!provider.api_base) return true;
		try {
			const host = new URL(provider.api_base).hostname.toLowerCase();
			return provider.provider_type === 'openai' ? host === 'api.openai.com' : host === 'api.anthropic.com';
		} catch {
			return false;
		}
	}

	async function loadProviderBilling({ fresh = false }: { fresh?: boolean } = {}) {
		if (!token) return;
		const generation = ++billingRequestGeneration;
		const requestToken = token;
		const requestProjectId = projectId;
		billingLoading = true;
		billingError = '';
		try {
			const snapshots = fresh
				? await api.get<ProviderBilling[]>(
					'/api/v1/chat/admin/providers/billing',
					requestToken,
					requestProjectId,
					{ refresh: true }
				)
				: await api.get<ProviderBilling[]>('/api/v1/chat/admin/providers/billing', requestToken, requestProjectId);
			if (generation !== billingRequestGeneration || requestToken !== token || requestProjectId !== projectId) return;
			billingByProvider = Object.fromEntries(snapshots.map((snapshot) => [snapshot.provider_id, snapshot]));
		} catch (caught) {
			if (generation !== billingRequestGeneration || requestToken !== token || requestProjectId !== projectId) return;
			billingByProvider = {};
			billingError = caught instanceof ApiError
				? t('configuration.billingStatusLookupFailed', { v0: caught.status })
				: t('configuration.couldNotRetrieveBillingStatus');
		} finally {
			if (generation === billingRequestGeneration && requestToken === token && requestProjectId === projectId) {
				billingLoading = false;
			}
		}
	}

	async function load({ freshBilling = false, preserveRows = false }: { freshBilling?: boolean; preserveRows?: boolean } = {}) {
		const scopeToken = token, scopeProjectId = projectId;
		const requestScope = accountScopeGeneration;
		if (modelOrderSaveTask) await modelOrderSaveTask;
		if (!token || !$authReady || $projectSwitching || requestScope !== accountScopeGeneration || scopeToken !== token || scopeProjectId !== projectId || destroyed) return;
		const generation = ++loadGeneration;
		resetModelDrag();
		const requestToken = token;
		const requestProjectId = projectId;
		++billingRequestGeneration;
		billingByProvider = {};
		billingLoading = false;
		if (!preserveRows) loading = true;
		try {
			const [ps, ms] = await Promise.all([
				api.get<Provider[]>('/api/v1/chat/admin/providers', requestToken, requestProjectId),
				api.get<Model[]>('/api/v1/chat/admin/models', requestToken, requestProjectId)
			]);
			if (generation !== loadGeneration || requestScope !== accountScopeGeneration || requestToken !== token || requestProjectId !== projectId || destroyed) return;
			providers = ps.toSorted((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id);
			if (mProviderId === '' && ps.length === 1) mProviderId = ps[0].id;
			models = sortModels(ms);
			recommendationDrafts = Object.fromEntries(models
				.filter((model) => (model.model_kind ?? 'text') === 'text' && model.is_active)
				.map((model) => [model.id, {
					rank: model.recommend_rank == null ? '' : String(model.recommend_rank),
					fallbackGroup: model.fallback_group ?? ''
				}]));
			defaultChatModelId = models.find((model) => model.is_default_chat)?.id ?? null;
			rememberModelOrders(models);
			uncertainRegistrations = Object.fromEntries(Object.entries(uncertainRegistrations).filter(([key]) => {
				const [providerId, modelName] = JSON.parse(key) as [number, string];
				return !registeredNames(providerId).has(modelName);
			}));
			if (registeredProviderId && !ps.some((provider) => provider.id === Number(registeredProviderId))) registeredProviderId = '';
			selectedModelIds = Object.fromEntries(visibleModels.filter((model) => selectedModelIds[model.id]).map((model) => [model.id, true]));
			void loadProviderBilling({ fresh: freshBilling });
			error = '';
		} catch (e) {
			if (generation !== loadGeneration || requestToken !== token || requestProjectId !== projectId || destroyed) return;
			error = e instanceof ApiError ? t('configuration.lookupFailedAlternate', { v0: e.status }) : t('configuration.serverError');
		} finally {
			if (generation === loadGeneration && requestToken === token && requestProjectId === projectId && !destroyed) loading = false;
		}
	}

	async function addProvider() {
		providerCreateAttempted = true;
		if (addingProvider || !pName.trim() || qualifierError(pApiProvider) || orderError(pSortOrder) || (isCompatibleChoice && compatibleBaseError(pApiBase, selectedProviderChoice.providerType))) return;
		providerCreateError = '';
		const choice = selectedProviderChoice;
		const requestToken = token, requestProjectId = projectId;
		const requestScope = accountScopeGeneration;
		addingProvider = true;
		try {
			const body: Record<string, unknown> = {
				name: pName.trim(),
				api_provider: pApiProvider.trim(),
				sort_order: Number(pSortOrder.trim()),
				provider_type: choice.providerType,
				auth_mode: choice.authMode
			};
			if (choice.authMode === 'api_key') {
				body.api_base = isCompatibleChoice ? pApiBase.trim() : null;
				body.api_key = pApiKey.trim() || null;
			}
			pApiKey = '';
			const created = await api.post<Provider>(
				'/api/v1/chat/admin/providers',
				body,
				requestToken,
				requestProjectId
			);
			if (requestScope !== accountScopeGeneration || requestToken !== token || requestProjectId !== projectId || destroyed) return;
			invalidateChatModels();
			pName = '';
			pType = 'openai';
			pApiBase = '';
			pApiKey = '';
			pApiProvider = 'openai';
			pSortOrder = '0';
			providerCreateAttempted = false;
			await load();
			await tick();
			if (requestScope !== accountScopeGeneration || requestToken !== token || requestProjectId !== projectId || destroyed) return;
			if (choice.authMode !== 'api_key') accountPanels[created.id]?.show();
			toast.success(t('configuration.providerAdded'));
		} catch (e) {
			if (requestScope === accountScopeGeneration && requestToken === token && requestProjectId === projectId && !destroyed) providerCreateError = metadataSaveError(e);
		} finally {
			if (requestScope === accountScopeGeneration && !destroyed) addingProvider = false;
		}
	}

	function openProviderEditor(provider: Provider) {
		if (!providers.includes(provider) || !$authReady || $projectSwitching) return;
		editingProvider = provider;
		editProviderName = provider.name;
		editApiProvider = provider.api_provider;
		editProviderOrder = String(provider.sort_order ?? 0);
		editApiBase = provider.api_base ?? '';
		providerEditAttempted = false;
		providerEditError = '';
	}

	async function saveProviderMetadata() {
		providerEditAttempted = true;
		if (!editingProvider || providerSaving || !editProviderName.trim() || qualifierError(editApiProvider) || orderError(editProviderOrder) || (editingProvider.provider_family === 'compatible' && compatibleBaseError(editApiBase, editingProvider.provider_type))) return;
		const requestToken = token, requestProjectId = projectId;
		const requestScope = accountScopeGeneration, provider = editingProvider;
		providerSaving = true;
		providerEditError = '';
		try {
			await api.patch(`/api/v1/chat/admin/providers/${editingProvider.id}`, {
				name: editProviderName.trim(), api_provider: editApiProvider.trim(), sort_order: Number(editProviderOrder.trim()),
				...(provider.provider_family === 'compatible' ? { api_base: editApiBase.trim() } : {})
			}, requestToken, requestProjectId);
			if (requestScope !== accountScopeGeneration || requestToken !== token || requestProjectId !== projectId || destroyed) return;
			invalidateChatModels();
			editingProvider = null;
			await load();
			toast.success(t('pricing.providerSaved'));
		} catch (e) {
			if (requestScope === accountScopeGeneration && requestToken === token && requestProjectId === projectId && !destroyed) providerEditError = metadataSaveError(e);
		} finally {
			if (requestScope === accountScopeGeneration && !destroyed) providerSaving = false;
		}
	}

	function resetModelDrag() {
		if (draggedModelId !== null && !modelOrderSaving) modelOrderStatus = '';
		draggedModelId = null;
		modelDragAllowedId = null;
		modelDropTarget = null;
	}

	function modelSiblings(model: Model) {
		return visibleModels.filter((row) => row.provider_id === model.provider_id && registeredModelKind(row) === registeredModelKind(model));
	}
	function handleModelPointerDown(event: PointerEvent | MouseEvent, model: Model) {
		const target = event.target instanceof Element ? event.target : null;
		if (event.button === 0 && !target?.closest('button, input, select, textarea, a, [contenteditable="true"]')) {
			modelDragAllowedId = model.id;
		} else {
			modelDragAllowedId = null;
		}
	}


	function startModelDrag(event: DragEvent, model: Model) {
		const target = event.target instanceof Element ? event.target : null;
		if (
			modelOrderBusy ||
			modelDragAllowedId !== model.id ||
			modelSiblings(model).length < 2 ||
			!event.dataTransfer ||
			Boolean(target?.closest('button, input, select, textarea, a, [contenteditable="true"]'))
		) {
			event.preventDefault();
			return;
		}
		modelDragAllowedId = null;
		event.dataTransfer.setData('text/plain', String(model.id));
		draggedModelId = model.id;
		modelDropTarget = null;
		modelOrderStatus = t('pricing.modelDragging', { name: displayModelTitle(model) });
	}

	function modelDropEdge(event: DragEvent): 'before' | 'after' {
		const targetElement = (event.currentTarget ?? event.target) as HTMLElement | null;
		const rect = targetElement?.getBoundingClientRect?.();
		if (!rect || rect.height <= 0) {
			return typeof event.clientY === 'number' && event.clientY < 0 ? 'before' : 'after';
		}
		return event.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
	}

	function allowModelDrop(event: DragEvent, target: Model) {
		const source = modelSiblings(target).find((row) => row.id === draggedModelId);
		if (modelOrderBusy || !source || source.id === target.id) {
			modelDropTarget = null;
			return;
		}
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
		modelDropTarget = { id: target.id, edge: modelDropEdge(event) };
	}

	function dropModel(event: DragEvent, target: Model) {
		const source = modelSiblings(target).find((row) => row.id === draggedModelId);
		const edge = modelDropTarget?.id === target.id ? modelDropTarget.edge : modelDropEdge(event);
		resetModelDrag();
		if (modelOrderBusy || !source || source.id === target.id) return;
		event.preventDefault();
		void reorderModel(source, target, edge);
	}

	function moveModel(model: Model, direction: 'up' | 'down') {
		const siblings = modelSiblings(model);
		const index = siblings.findIndex((row) => row.id === model.id);
		const target = siblings[index + (direction === 'up' ? -1 : 1)];
		if (target) void reorderModel(model, target, direction === 'up' ? 'before' : 'after', direction);
	}

	function sortModels(rows: Model[]): Model[] {
		const providerRanks = new Map(providers.map((provider) => [provider.id, provider.sort_order ?? 0]));
		return rows.toSorted((a, b) =>
			(providerRanks.get(a.provider_id) ?? 0) - (providerRanks.get(b.provider_id) ?? 0)
			|| a.provider_id - b.provider_id || (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id);
	}

	function rememberModelOrders(rows: Model[]) {
		savedModelOrders.clear();
		for (const row of rows) {
			const siblings = savedModelOrders.get(row.provider_id) ?? [];
			siblings.push(row);
			savedModelOrders.set(row.provider_id, siblings);
		}
	}

	// Compare JSON data by value, not object identity or property serialization order.
	function sameModelData(left: unknown, right: unknown): boolean {
		if (left === right) return true;
		if (!left || !right || typeof left !== 'object' || typeof right !== 'object' || Array.isArray(left) !== Array.isArray(right)) return false;
		const a = left as Record<string, unknown>, b = right as Record<string, unknown>;
		const keys = Object.keys(a);
		return keys.length === Object.keys(b).length && keys.every((key) => Object.hasOwn(b, key) && sameModelData(a[key], b[key]));
	}

	async function reconcileModelOrders(current: () => boolean) {
		const revision = modelOrderRevision;
		try {
			const rows = await api.get<Model[]>('/api/v1/chat/admin/models', token, projectId);
			if (!current() || revision !== modelOrderRevision || draggedModelId !== null) return;
			const sorted = sortModels(rows);
			rememberModelOrders(sorted);
			if (!sameModelData(models, sorted)) models = sorted;
			selectedModelIds = Object.fromEntries(visibleModels.filter((row) => selectedModelIds[row.id]).map((row) => [row.id, true]));
		} catch (caught) {
			if (current() && revision === modelOrderRevision && !modelOrderSaveError) {
				modelOrderSaveError = caught instanceof ApiError
					? t('configuration.lookupFailedAlternate', { v0: caught.status }) : t('configuration.serverError');
			}
		}
	}

	// Serial CAS saves: each provider keeps only its latest queued order, and the next
	// request expects the order confirmed by the previous 204.
	async function saveModelOrders() {
		const requestToken = token, requestProjectId = projectId;
		const generation = ++modelOrderGeneration;
		const current = () => generation === modelOrderGeneration && requestToken === token && requestProjectId === projectId && !destroyed;
		modelOrderSaving = true;
		try {
			do {
				while (pendingModelOrders.size > 0 && current()) {
					const [providerId, orderedIds] = pendingModelOrders.entries().next().value!;
					pendingModelOrders.delete(providerId);
					const saved = savedModelOrders.get(providerId) ?? [];
					const expectedIds = saved.map((row) => row.id);
					if (sameModelData(expectedIds, orderedIds)) continue;
					await api.post('/api/v1/chat/admin/models/reorder', {
						provider_id: providerId, expected_model_ids: expectedIds, model_ids: orderedIds
					}, requestToken, requestProjectId);
					if (!current()) return;
					const byId = new Map(saved.map((row) => [row.id, row]));
					savedModelOrders.set(providerId, orderedIds.map((id, sort_order) => ({ ...byId.get(id)!, sort_order })));
					invalidateChatModels();
				}
				if (!current()) return;
				// Keep keyed cards mounted; a newer move invalidates this read and stays queued.
				await reconcileModelOrders(current);
				if (!current()) return;
			} while (pendingModelOrders.size > 0);
			modelOrderStatus = t('pricing.modelOrderSaved');
			toast.success(t('pricing.modelOrderSaved'));
		} catch (caught) {
			if (!current()) return;
			modelOrderRecovering = true;
			pendingModelOrders.clear();
			++modelOrderRevision;
			const savedById = new Map([...savedModelOrders.values()].flat().map((row) => [row.id, row]));
			models = sortModels(models.map((row) => ({ ...row, sort_order: savedById.get(row.id)?.sort_order ?? row.sort_order })));
			modelOrderSaveError = caught instanceof ApiError && caught.status === 409
				? t('pricing.modelOrderConflict')
				: t('pricing.modelOrderSaveFailed', { status: caught instanceof ApiError ? ` (${caught.status})` : '' });
			modelOrderStatus = t('pricing.modelOrderFailed');
			await reconcileModelOrders(current);
		} finally {
			if (current()) {
				modelOrderSaving = false;
				modelOrderRecovering = false;
				modelOrderSaveTask = null;
			}
		}
	}

	async function reorderModel(source: Model, target: Model, edge: 'before' | 'after', focusMove?: 'up' | 'down') {
		if (!token || modelOrderBusy || source.id === target.id || source.provider_id !== target.provider_id) return;
		const siblings = modelSiblings(source);
		if (!siblings.some((row) => row.id === source.id) || !siblings.some((row) => row.id === target.id)) return;
		const visibleIds = new Set(siblings.map((row) => row.id));
		const reordered = siblings.filter((row) => row.id !== source.id).map((row) => row.id);
		reordered.splice(reordered.indexOf(target.id) + (edge === 'after' ? 1 : 0), 0, source.id);
		const expectedIds = models.filter((row) => row.provider_id === source.provider_id).map((row) => row.id);
		// Permute only this kind's slots in the provider's complete order.
		let visibleIndex = 0;
		const orderedIds = expectedIds.map((id) => visibleIds.has(id) ? reordered[visibleIndex++] : id);
		if (orderedIds.every((id, index) => id === expectedIds[index])) return;
		const byId = new Map(models.map((row) => [row.id, row]));
		const orderedModels = orderedIds.map((id, sort_order) => ({ ...byId.get(id)!, sort_order }));
		let providerIndex = 0;
		models = models.map((row) => row.provider_id === source.provider_id ? orderedModels[providerIndex++] : row);
		const revision = ++modelOrderRevision;
		const requestToken = token, requestProjectId = projectId;
		pendingModelOrders.set(source.provider_id, orderedIds);
		modelOrderSaveError = '';
		modelOrderStatus = t('pricing.modelOrderSaving');
		if (!modelOrderSaveTask) modelOrderSaveTask = saveModelOrders();
		resetModelDrag();
		if (focusMove) {
			await tick();
			if (revision === modelOrderRevision && requestToken === token && requestProjectId === projectId && !destroyed) {
				document.querySelector<HTMLButtonElement>(`[data-model-id="${source.id}"] [data-model-move="${focusMove}"] button:not(:disabled), [data-model-id="${source.id}"] [data-model-move] button:not(:disabled)`)?.focus();
			}
		}
	}

	async function deleteProvider(id: number) {
		if (!(await confirmDialog(t('configuration.deleteThisProviderItsAssociatedModelsWillAlsoBe')))) return;
		try {
			await api.delete(`/api/v1/chat/admin/providers/${id}`, token, projectId);
			invalidateChatModels();
			await load();
		} catch {
			toast.error(t('configuration.deleteFailed'));
		}
	}

	async function toggleProvider(p: Provider) {
		try {
			await api.patch(`/api/v1/chat/admin/providers/${p.id}`, { is_active: !p.is_active }, token, projectId);
			await load();
		} catch {
			toast.error(t('configuration.changeFailed'));
		}
	}


	function openBillingKeyModal(provider: Provider) {
		billingKeyProvider = provider;
		billingAdminKey = '';
		billingKeyModalOpen = true;
	}

	function closeBillingKeyModal() {
		billingKeyModalOpen = false;
		billingKeyProvider = null;
		billingAdminKey = '';
	}

	async function saveBillingAdminKey() {
		if (!billingKeyProvider) return;
		const provider = billingKeyProvider;
		billingKeyBusy = true;
		try {
			await api.patch(
				`/api/v1/chat/admin/providers/${provider.id}`,
				{ billing_admin_key: billingAdminKey.trim() || null },
				token,
				projectId
			);
			closeBillingKeyModal();
			await load({ freshBilling: true });
			toast.success(t('configuration.organizationUsageAdminKeyUpdated'));
		} catch (caught) {
			toast.error(caught instanceof ApiError ? caught.message : t('configuration.adminKeyUpdateFailed'));
		} finally {
			billingKeyBusy = false;
		}
	}


	function providerAuthMode(provider: Provider): 'api_key' | 'chatgpt_device' | 'anthropic_subscription' {
		return provider.auth_mode ?? 'api_key';
	}

	function isSubscriptionProviderId(providerId: number | ''): boolean {
		if (!providerId) return false;
		const provider = providers.find((candidate) => candidate.id === providerId);
		return provider ? providerAuthMode(provider) !== 'api_key' : false;
	}

	function mediaProviderSupported(providerId: number | ''): boolean {
		const provider = providers.find((candidate) => candidate.id === providerId);
		if (!provider || providerAuthMode(provider) !== 'api_key') return false;
		const officialBases: Record<string, string[]> = {
			openai: ['https://api.openai.com', 'https://api.openai.com/v1'],
			gemini: ['https://generativelanguage.googleapis.com', 'https://generativelanguage.googleapis.com/v1beta']
		};
		const allowed = officialBases[provider.provider_type];
		return !!allowed && (provider.api_base === null || allowed.includes(provider.api_base.replace(/\/+$/, '')));
	}
	function decisionProviderSupported(providerId: number | ''): boolean {
		return providers.some((provider) => provider.id === providerId && provider.provider_type === 'gemini') && mediaProviderSupported(providerId);
	}
	const manualProviderError = $derived(
		!mProviderId || mKind === 'text' ? undefined
			: mKind === 'decision' ? (decisionProviderSupported(mProviderId) ? undefined : t('pricing.decisionProviderRequired'))
			: mediaProviderSupported(mProviderId) ? undefined : t('pricing.mediaProviderRequired')
	);

	function clearProviderSecrets() {
		pApiBase = '';
		pApiKey = '';
	}

	function handleProviderChoiceChange() {
		clearProviderSecrets();
	}


	async function addModel() {
		manualPricingAttempted = true;
		if (!creationOpen || creationMethod !== 'manual' || manualOutcomeUnknown || addingModel || !mProviderId || !mName.trim()) { toast.error(t('configuration.enterAProviderAndModelName')); return; }
		if (registrationUncertain(mProviderId, mName)) { manualOutcomeUnknown = true; return; }
		if (manualProviderError) { toast.error(manualProviderError); return; }
		if (!cachePricingAvailable || inputTokenOnly(mKind)) { mCachePrices = emptyCachePriceInputs(); mCacheErrors = {}; }
		const cache = parseCachePrices(mCachePrices);
		if (mKind !== 'image') {
			if (mInputPrice.trim() && !CACHE_PRICE_PATTERN.test(mInputPrice.trim())) { toast.error(t('pricing.reviewRateError')); return; }
			if (!inputTokenOnly(mKind) && mOutputPrice.trim() && !CACHE_PRICE_PATTERN.test(mOutputPrice.trim())) { toast.error(t('pricing.reviewRateError')); return; }
		}
		mCacheErrors = cache.errors;
		const prices = pricePayload(mInputPrice, inputTokenOnly(mKind) ? '' : mOutputPrice);
		const message = mKind === 'image' ? imagePricingError(mImagePricing, false, providerType(mProviderId)) : pricingError(mKind, mPricing);
		if (message) toast.error(message);
		if ((mKind !== 'image' && Object.keys(cache.errors).length) || message) return;
		if (compatibleProvider(mProviderId) && !(mKind === 'image' ? imagePricingReady(mImagePricing, false) : requiredManualRates(mKind, mInputPrice, mOutputPrice, mPricing))) { toast.error(nativeT('compatible.requiredRates')); return; }
		const pricing = mKind === 'image' ? null : pricingPayload(mKind, mPricing);
		const requestToken = token, requestProjectId = projectId, providerId = mProviderId;
		const generation = ++creationGeneration;
		const isCurrent = () => !destroyed && creationOpen && creationMethod === 'manual' && generation === creationGeneration && token === requestToken && projectId === requestProjectId && mProviderId === providerId;
		const body = {
			provider_id: providerId, model_name: mName.trim(), display_name: mDisplay.trim() || null,
			model_kind: mKind,
			...(mKind === 'image' ? imagePricingPayload(mImagePricing, false) : {
				...(mKind === 'text' ? prices : Object.fromEntries(Object.entries(prices).filter(([, value]) => value !== null))), ...presentCachePrices(cache.values),
				...(pricing ? { media_pricing: pricing } : {})
			}),
			// Lumen creates rows active by default; image rows activate only after readiness.
			...(mKind === 'image' ? { is_active: false } : {})
		};
		addingModel = true;
		try {
			const created = await api.post<Model>('/api/v1/chat/admin/models', body, requestToken, requestProjectId);
			invalidateChatModels();
			if (!isCurrent()) return;
			const hold = mKind === 'image' ? await activateCreatedImage(created, requestToken, requestProjectId) : null;
			if (!isCurrent()) return;
			mName = ''; mDisplay = ''; mInputPrice = ''; mOutputPrice = '';
			mCachePrices = emptyCachePriceInputs(); mCacheErrors = {}; mPricing = pricingDraft();
			mImagePricing = imagePricingDraft();
			await load();
			if (isCurrent()) {
				if (hold) toast.error(`${t('pricing.imageSavedInactive')} ${imageHoldText(hold)}`);
				else toast.success(t('configuration.modelAdded'));
				addingModel = false; resetCreation();
			}
		} catch (e) {
			if (isCurrent()) {
				manualOutcomeUnknown = !knownRegistrationFailure(e);
				if (manualOutcomeUnknown) uncertainRegistrations = { ...uncertainRegistrations, [JSON.stringify([providerId, body.model_name])]: true };
				toast.error(manualOutcomeUnknown ? t('configuration.registrationOutcomeUnknown') : t('configuration.addFailed'));
			}
		} finally {
			if (isCurrent()) addingModel = false;
		}
	}

	function formatPricePerMillion(price: string | number | null | undefined): string {
		if (price === null || price === undefined) return t('configuration.pricingUnverified');
		return String(price).replace(/(\.\d*?[1-9])0+$/, '$1').replace(/\.0+$/, '');
	}

	function formatNumber(value: number): string {
		return value.toLocaleString(intlLocale());
	}

	/** Display-only formatting: never use localized rates in request drafts or payloads. */
	function displayPrice(price: string | number | null | undefined): string {
		if (price === null || price === undefined) return t('configuration.pricingUnverified');
		const raw = normalizeDecimalString(String(price));
		const locale = intlLocale();
		if (/^(?:\d+(?:\.\d+)?|\.\d+)[eE][+-]?\d+$/.test(raw)) {
			const value = Number(raw);
			return Number.isFinite(value) && value !== 0 ? value.toLocaleString(locale, { maximumSignificantDigits: 21 }) : raw;
		}
		if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw)) return raw;
		const [integer, fraction] = raw.split('.');
		const grouped = BigInt(integer || '0').toLocaleString(locale);
		const decimal = new Intl.NumberFormat(locale).formatToParts(1.1).find((part) => part.type === 'decimal')?.value ?? '.';
		return fraction ? `${grouped}${decimal}${fraction}` : grouped;
	}

	function pricePayload(input: string, output: string): { input_price_per_million: string | null; output_price_per_million: string | null } {
		return { input_price_per_million: input.trim() || null, output_price_per_million: output.trim() || null };
	}

	function openPriceEditor(model: Model) {
		if (!models.includes(model) || !$authReady || $projectSwitching) return;
		editingPrice = model;
		priceScopeToken = token; priceScopeProjectId = projectId;
		priceScopeGeneration = accountScopeGeneration;
		followPriceUnknown = false;
		editInputPrice = model.input_price_per_million ?? '';
		editOutputPrice = model.output_price_per_million ?? '';
		editCachePrices = cachePriceInputsFrom(model);
		editCacheErrors = {};
		editPricing = pricingDraft(model.media_pricing);
		if (model.model_kind === 'image') {
			const catalog = model.catalog_entry?.kind === 'image' ? model.catalog_entry : null;
			const stored = (price: string | null | undefined) => price == null ? null : normalizeDecimalString(price);
			editImagePricing = imagePricingDraft(model.media_pricing, {
				input_price_per_million: stored(model.input_price_per_million),
				cache_read_price_per_million: stored(model.cache_read_price_per_million)
			}, catalog?.media_pricing, {
				input_price_per_million: catalog?.token_pricing?.input,
				cache_read_price_per_million: catalog?.token_pricing?.cache_read
			});
		}
	}

	async function savePrice() {
		if (!editingPrice || priceSaving || destroyed || accountScopeGeneration !== priceScopeGeneration || token !== priceScopeToken || projectId !== priceScopeProjectId) return;
		const model = editingPrice, requestToken = token, requestProjectId = projectId, scope = accountScopeGeneration;
		const kind = model.model_kind ?? 'text';
		const useCatalog = model.catalog_entry?.kind === 'image';
		const message = kind === 'image' ? imagePricingError(editImagePricing, useCatalog, providerType(model.provider_id)) : pricingError(kind, editPricing);
		if (message) { toast.error(message); return; }
		let body: Record<string, unknown>;
		if (kind === 'image') {
			body = imagePricingPayload(editImagePricing, useCatalog);
		} else {
			const cache = cachePricingSupported(model) && !inputTokenOnly(kind) ? changedCachePrices(editCachePrices, cachePriceInputsFrom(model)) : { values: {}, errors: {} };
			editCacheErrors = cache.errors;
			if (Object.keys(cache.errors).length) return;
			// Untouched text prices stay absent; cache/media edits never rewrite independent stored rates.
			const prices = Object.fromEntries(
				Object.entries(pricePayload(editInputPrice, inputTokenOnly(kind) ? '' : editOutputPrice)).filter(([key, value]) => value !== (model[key as keyof Model] ?? null))
			);
			const pricing = pricingPayload(kind, editPricing, model.media_pricing);
			body = { ...prices, ...cache.values, ...(!pricingEquals(pricing ?? {}, model.media_pricing ?? {}) ? { media_pricing: pricing } : {}) };
		}
		if (model.provider_family === 'compatible' && !(kind === 'image'
			? imagePricingReady(editImagePricing, false) : requiredManualRates(kind, editInputPrice, editOutputPrice, editPricing))) { toast.error(nativeT('compatible.requiredRates')); return; }
		if (!Object.keys(body).length) { editingPrice = null; return; }
		priceSaving = true;
		try {
			await api.patch(`/api/v1/chat/admin/models/${model.id}`, body, requestToken, requestProjectId);
			invalidateChatModels();
			if (destroyed || scope !== accountScopeGeneration || editingPrice !== model || token !== requestToken || projectId !== requestProjectId) return;
			editingPrice = null;
			await load();
			if (!destroyed && scope === accountScopeGeneration && token === requestToken && projectId === requestProjectId) toast.success(t('configuration.modelPricingSaved'));
		} catch (e) {
			if (!destroyed && scope === accountScopeGeneration && editingPrice === model && token === requestToken && projectId === requestProjectId) {
				const hold = imageNotReadyHold(e);
				toast.error(hold ? imageHoldText(hold) : e instanceof ApiError ? e.message : t('configuration.couldNotSavePricing'));
			}
		} finally {
			if (!destroyed && scope === accountScopeGeneration) priceSaving = false;
		}
	}

	async function followPublishedPrices() {
		const model = editingPrice;
		if (!model || model.provider_family !== 'native' || !model.catalog_entry || priceSaving || followPriceUnknown || accountScopeGeneration !== priceScopeGeneration || !$authReady || $projectSwitching) return;
		const scope = accountScopeGeneration, requestToken = token, requestProjectId = projectId;
		const current = () => !destroyed && scope === accountScopeGeneration && editingPrice === model;
		priceSaving = true;
		try {
			await api.patch(`/api/v1/chat/admin/models/${model.id}`, { ...FOLLOW_NATIVE_CATALOG_PRICES }, requestToken, requestProjectId);
			invalidateChatModels();
			if (!current()) return;
			editingPrice = null;
			await load();
			if (!destroyed && scope === accountScopeGeneration) toast.success(nativeT('price.followSaved'));
		} catch (caught) {
			if (current()) {
				followPriceUnknown = !knownRegistrationFailure(caught);
				toast.error(followPriceUnknown ? t('configuration.registrationOutcomeUnknown') : metadataSaveError(caught));
			}
		} finally { if (!destroyed && scope === accountScopeGeneration) priceSaving = false; }
	}

	function capabilityState(model: Model): 'override' | 'metadata' | 'unknown' {
		if (model.capability_source === 'override') return 'override';
		const caps = model.effective_capabilities ?? model.capabilities;
		if ((model.effective_capability_source || model.capability_source) && (caps?.vision || caps?.reasoning || caps?.tool_call || caps?.attachment || caps?.context_limit || caps?.decisions)) {
			return 'metadata';
		}
		return 'unknown';
	}

	function capabilityStatus(model: Model): string {
		const state = capabilityState(model);
		if (state === 'override') return t('configuration.adminCapabilitySettingsExecutionUnverified');
		if (state === 'metadata') return t('configuration.capabilityMetadataExecutionUnverified');
		return t('configuration.advancedCapabilitiesUnverified');
	}

	function openCapabilityEditor(model: Model) {
		if (!models.includes(model) || !$authReady || $projectSwitching) return;
		editingCapabilities = model;
		capScopeGeneration = accountScopeGeneration;
		const caps = model.capabilities ?? model.effective_capabilities;
		capVision = caps?.vision ?? false;
		capReasoning = caps?.reasoning ?? false;
		capToolCall = caps?.tool_call ?? false;
		capAttachment = caps?.attachment ?? false;
		capDecisions = caps?.decisions ?? false;
		capSuggestedInputLimit = !model.capabilities && !model.effective_capabilities?.context_limit && discoverId === model.provider_id
			? discovery?.candidates?.find((candidate) => candidate.id === model.model_name)?.input_token_limit ?? null
			: null;
		capContextLimit = model.capabilities
			? model.capabilities.context_limit == null ? '' : String(model.capabilities.context_limit)
			: model.effective_capabilities?.context_limit
				? String(model.effective_capabilities.context_limit)
				: capSuggestedInputLimit != null ? String(capSuggestedInputLimit) : '';
		capError = '';
	}

	function contextLimitError(raw: string): string | undefined {
		const value = raw.trim();
		if (!value) return undefined;
		const parsed = Number(value);
		return /^\d+$/.test(value) && Number.isSafeInteger(parsed) && parsed > 0
			? undefined : t('configuration.enterAContextLimitAsAnIntegerGreaterThan');
	}

	async function saveCapabilities() {
		if (!editingCapabilities || capSaving || capScopeGeneration !== accountScopeGeneration || !$authReady || $projectSwitching) return;
		const value = capContextLimit.trim();
		if (contextLimitError(value)) return;
		const contextLimit = value ? Number(value) : null;
		const model = editingCapabilities;
		const scope = accountScopeGeneration, requestToken = token, requestProjectId = projectId;
		const current = () => !destroyed && accountScopeGeneration === scope && editingCapabilities === model;
		capSaving = true;
		capError = '';
		try {
			await api.patch(`/api/v1/chat/admin/models/${model.id}`, {
				capabilities: {
					vision: capVision,
					reasoning: capReasoning,
					tool_call: capToolCall,
					attachment: capAttachment,
					decisions: capDecisions,
					...(model.capabilities?.prompt_caching !== undefined ? { prompt_caching: model.capabilities.prompt_caching } : {}),
					...(model.capabilities?.structured_output !== undefined ? { structured_output: model.capabilities.structured_output } : {}),
					...(model.capabilities?.web_search !== undefined ? { web_search: model.capabilities.web_search } : {}),
					modalities: (model.capabilities ?? model.effective_capabilities)?.modalities ?? null,
					reasoning_options: (model.capabilities ?? model.effective_capabilities)?.reasoning_options ?? [],
					context_limit: contextLimit
				}
			}, requestToken, requestProjectId);
			invalidateChatModels();
			if (!current()) return;
			editingCapabilities = null;
			await load();
			if (!destroyed && scope === accountScopeGeneration) toast.success(t('configuration.modelCapabilitiesSavedVerifyExecutionSupportSeparately'));
		} catch (e) {
			if (current()) capError = e instanceof ApiError ? e.message : t('configuration.couldNotSaveCapabilitiesTryAgain');
		} finally {
			if (!destroyed && scope === accountScopeGeneration) capSaving = false;
		}
	}


	async function discover(providerId: number) {
		if (discoverId === providerId) {
			resetDiscovery();
			return;
		}
		resetDiscovery();
		discoverId = providerId;
		await retryDiscovery();
	}

	async function retryDiscovery() {
		const providerId = discoverId;
		if (providerId === null || mProviderId !== providerId || registeringBulk) return;
		const generation = ++discoveryGeneration;
		const requestToken = token;
		const requestProjectId = projectId;
		discovering = true;
		discoveryError = '';
		discovery = null;
		selectedAvail = {};
		registrationReview = null;
		try {
			const result = await api.get<DiscoveryResult>(
				`/api/v1/chat/admin/providers/${providerId}/available-models`,
				requestToken,
				requestProjectId
			);
			if (!discoveryIsCurrent(generation, providerId, requestToken, requestProjectId)) return;
			if (result.provider_id !== undefined && result.provider_id !== providerId) {
				discoveryError = t('configuration.receivedDiscoveryResultsForADifferentProviderFetchAgain');
				return;
			}
			discovery = result.live_status === 'error'
				? { ...result, source: 'none', models: [], candidates: [], complete: false }
				: result;
		} catch {
			if (discoveryIsCurrent(generation, providerId, requestToken, requestProjectId)) {
				discoveryError = t('configuration.modelLookupFailedCheckTheConnectionAndApiKey');
			}
		} finally {
			if (discoveryIsCurrent(generation, providerId, requestToken, requestProjectId)) discovering = false;
		}
	}

	function reviewSelected() {
		if (discoverId === null || !discovery || discovery.live_status === 'error' || registeringBulk) return;
		const registered = registeredNames(discoverId);
		const candidates = discovery.candidates
			.filter((candidate) => selectedAvail[candidate.id] && !registered.has(candidate.id) && !registrationUncertain(discoverId ?? '', candidate.id) && !['success', 'unknown'].includes(registrationOutcomes[candidate.id]));
		if (candidates.length === 0) {
			toast.error(t('pricing.registrationRequired'));
			return;
		}
		// Retain known outcomes when returning to selection; successful/uncertain writes are never replayed.
		registrationMode = null;
		registrationReview = {
			providerId: discoverId,
			providerName: providerName(discoverId),
			entries: candidates.map((candidate) => ({
				name: candidate.id,
				modelName: candidate.id,
				displayName: candidate.display_name ?? '',
				kind: knownModelKind(candidate.model_kind) ?? (candidate.model_kind == null && candidate.purpose === 'chat' ? 'text' : ''),
				inputPrice: '',
				outputPrice: '',
				inputTokenLimit: candidate.input_token_limit ?? null,
				outputTokenLimit: candidate.output_token_limit ?? null,
				purpose: candidate.purpose ?? 'unknown',
				catalogEntry: candidate.catalog_entry ?? null,
				mediaPricing: pricingDraft(),
				imagePricing: imagePricingDraft(null, null, candidate.catalog_entry?.kind === 'image' ? candidate.catalog_entry.media_pricing : null, {
					input_price_per_million: candidate.catalog_entry?.token_pricing?.input,
					cache_read_price_per_million: candidate.catalog_entry?.token_pricing?.cache_read
				}),
				cachePrices: emptyCachePriceInputs(),
			})),
			token,
			projectId
		};
	}

	function knownRegistrationFailure(error: unknown): boolean {
		return error instanceof ApiError && [400, 401, 403, 404, 409, 422, 429].includes(error.status);
	}

	interface ImageActivationHold { message: string; unsupported: string[] }
	/** Lumen's atomic 409 `image_pricing_not_ready` rejection; the row keeps its previous state. */
	function imageNotReadyHold(error: unknown): ImageActivationHold | null {
		const rejected = error instanceof ApiError ? error.imagePricingNotReady : undefined;
		if (!rejected) return null;
		return {
			message: imageReadinessMessage({ ready: false, reason: rejected.reason, executable_variants: [], unsupported_variants: rejected.unsupported_variants, supported_variants: [] })!,
			unsupported: rejected.unsupported_variants
		};
	}
	function imageHoldText(hold: ImageActivationHold): string {
		return hold.unsupported.length ? `${hold.message} ${t('pricing.imageUnsupportedVariantList', { variants: hold.unsupported.join(', ') })}` : hold.message;
	}
	/** Image rows are created inactive; activate only when Lumen reports the saved pricing ready. */
	async function activateCreatedImage(created: Model, requestToken: string | undefined, requestProjectId: string | undefined): Promise<ImageActivationHold | null> {
		const readiness = created?.image_pricing_readiness;
		if (readiness?.ready === false) return { message: imageReadinessMessage(readiness)!, unsupported: readiness.unsupported_variants };
		try {
			await api.patch(`/api/v1/chat/admin/models/${created.id}`, { is_active: true }, requestToken, requestProjectId);
			return null;
		} catch (error) {
			return imageNotReadyHold(error)
				?? { message: knownRegistrationFailure(error) ? t('pricing.imageActivationFailed') : t('configuration.registrationOutcomeUnknown'), unsupported: [] };
		}
	}

	async function registerSelected(activate: boolean) {
		if (!registrationReview || registeringBulk || (registrationMode && registrationMode !== (activate ? 'active' : 'inactive'))) return;
		const review: RegistrationReview = {
			...registrationReview,
			entries: registrationReview.entries.map((entry) => ({ ...entry }))
		};
		const pending = review.entries.filter((entry) => registrationOutcomes[entry.name] !== 'success' && registrationOutcomes[entry.name] !== 'unknown');
		if (pending.some((entry) => reviewPriceError(entry)) || (activate && !reviewCanActivate(review))) {
			toast.error(t('configuration.toActivateEnterBothExactInputAndOutputRates'));
			return;
		}
		const generation = ++registrationGeneration;
		if (!registrationIsCurrent(generation, review)) return;
		registrationMode = activate ? 'active' : 'inactive';
		registeringBulk = true;
		let ok = 0;
		const failed: string[] = [];
		try {
			for (const entry of pending) {
				if (!registrationIsCurrent(generation, review)) break;
				// Earlier items may have targeted this edited name and left its write uncertain.
				if (registrationUncertain(review.providerId, entry.modelName)) {
					failed.push(entry.name);
					registrationOutcomes = { ...registrationOutcomes, [entry.name]: 'unknown' };
					continue;
				}
				registrationOutcomes = { ...registrationOutcomes, [entry.name]: 'pending' };
				const inputPrice = entry.inputPrice.trim();
				const outputPrice = inputTokenOnly(entry.kind) ? '' : entry.outputPrice.trim();
				const cachePrices = inputTokenOnly(entry.kind) ? {} : presentCachePrices(parseCachePrices(entry.cachePrices).values);
				const pricing = entry.kind === 'image' ? null : pricingPayload(entry.kind || 'text', entry.mediaPricing);
				try {
					// Lumen decides image readiness from the saved pricing, so image rows are
					// created inactive and activated only after it reports them executable.
					const holdActivation = activate && entry.kind === 'image';
					const created = await api.post<Model>(
						'/api/v1/chat/admin/models',
						{
							provider_id: review.providerId,
							model_name: entry.modelName.trim(),
							model_kind: entry.kind,
							...(entry.displayName.trim() ? { display_name: entry.displayName.trim() } : {}),
							...(entry.kind === 'image' ? imagePricingPayload(entry.imagePricing, matchingReviewCatalog(entry)) : {
								...(inputPrice ? { input_price_per_million: inputPrice } : {}),
								...(outputPrice ? { output_price_per_million: outputPrice } : {}),
								...cachePrices,
								...(pricing ? { media_pricing: pricing } : {})
							}),
							is_active: activate && !holdActivation
						},
						review.token,
						review.projectId
					);
					const hold = holdActivation ? await activateCreatedImage(created, review.token, review.projectId) : null;
					if (hold) activationHeld = { ...activationHeld, [entry.name]: hold };
					ok++;
					invalidateChatModels();
					if (registrationIsCurrent(generation, review)) registrationOutcomes = { ...registrationOutcomes, [entry.name]: 'success' };
				} catch (error) {
					failed.push(entry.name);
					if (registrationIsCurrent(generation, review)) {
						const outcome = knownRegistrationFailure(error) ? 'failed' : 'unknown';
						registrationOutcomes = { ...registrationOutcomes, [entry.name]: outcome };
						if (outcome === 'unknown') uncertainRegistrations = { ...uncertainRegistrations, [JSON.stringify([review.providerId, entry.modelName.trim()])]: true };
					}
				}
			}
			if (!registrationIsCurrent(generation, review)) return;
			if (ok > 0) await load();
			if (!registrationIsCurrent(generation, review)) return;
			const held = pending.filter((entry) => activationHeld[entry.name]).length;
			if (ok > held) toast.success(t('configuration.modelsAlternate', { v0: formatNumber(ok - held), v1: activate ? t('configuration.registeredAndActivated') : t('configuration.savedAsInactive') }));
			if (held > 0) toast.error(t('pricing.imageActivationHeld', { count: formatNumber(held) }));
			if (review.entries.some((entry) => registrationOutcomes[entry.name] === 'unknown')) toast.error(t('configuration.registrationOutcomeUnknown'));
			else if (failed.length > 0) toast.error(t('configuration.modelsFailedToRegisterYouCanRetryOnlyThe', { v0: formatNumber(failed.length) }));
			selectedAvail = Object.fromEntries(failed.filter((name) => registrationOutcomes[name] === 'failed').map((name) => [name, true]));
			if (failed.length === 0 && held === 0 && !review.entries.some((entry) => registrationOutcomes[entry.name] === 'unknown')) closeCreationAfterRegistration();
		} finally {
			if (registrationIsCurrent(generation, review)) registeringBulk = false;
		}
	}

	function closeCreationAfterRegistration() {
		registeringBulk = false;
		resetCreation();
	}

	function toggleAllFiltered(checked: boolean) {
		const next = { ...selectedAvail };
		for (const candidate of filteredAvailable) {
			next[candidate.id] = checked;
		}
		selectedAvail = next;
	}

	async function deleteModel(id: number) {
		if (!(await confirmDialog(t('configuration.deleteThisModel')))) return;
		try {
			await api.delete(`/api/v1/chat/admin/models/${id}`, token, projectId);
			invalidateChatModels();
			await load();
		} catch {
			toast.error(t('configuration.deleteFailed'));
		}
	}

	function toggleAllModels(checked: boolean) {
		const next: Record<number, boolean> = {};
		if (checked) for (const m of visibleModels) next[m.id] = true;
		selectedModelIds = next;
	}

	async function deleteSelectedModels() {
		const ids = [...selectedVisibleIds];
		const requestToken = token, requestProjectId = projectId;
		if (ids.length === 0) return;
		if (!(await confirmDialog(t('configuration.deleteTheSelectedModels', { v0: formatNumber(ids.length) })))) return;
		if (requestToken !== token || requestProjectId !== projectId || destroyed) return;
		const visibleIds = new Set(selectedVisibleIds);
		const confirmedIds = ids.filter((id) => visibleIds.has(id));
		if (confirmedIds.length === 0) return;
		deletingBulk = true;
		let ok = 0;
		const failed: string[] = [];
		try {
			for (const id of confirmedIds) {
				if (requestToken !== token || requestProjectId !== projectId || destroyed) return;
				try {
					await api.delete(`/api/v1/chat/admin/models/${id}`, requestToken, requestProjectId);
					ok++;
					invalidateChatModels();
				} catch {
					failed.push(String(id));
				}
			}
			if (requestToken !== token || requestProjectId !== projectId || destroyed) return;
			selectedModelIds = {};
			await load();
			if (ok > 0) toast.success(t('configuration.modelsDeleted', { v0: formatNumber(ok) }));
			if (failed.length > 0) toast.error(t('configuration.modelsFailedToDelete', { v0: formatNumber(failed.length) }));
		} finally {
			deletingBulk = false;
		}
	}

	async function toggleModel(m: Model) {
		if (!m.is_active && m.provider_family === 'compatible' && !requiredManualRates(m.model_kind ?? 'text', m.input_price_per_million ?? '', m.output_price_per_million ?? '', pricingDraft(m.media_pricing))) {
			toast.error(nativeT('compatible.requiredRates'));
			return;
		}
		const readinessMessage = !m.is_active && m.model_kind === 'image' ? imageReadinessMessage(m.image_pricing_readiness) : null;
		if (readinessMessage) {
			toast.error(imageHoldText({ message: readinessMessage, unsupported: m.image_pricing_readiness?.unsupported_variants ?? [] }));
			return;
		}
		if ((m.model_kind ?? 'text') === 'text' && !m.is_active && (m.effective_input_price_per_million == null || m.effective_output_price_per_million == null)) {
			toast.error(t('configuration.inputAndOutputRatesAreUnverifiedEditPricingOr'));
			return;
		}
		try {
			await api.patch(`/api/v1/chat/admin/models/${m.id}`, { is_active: !m.is_active }, token, projectId);
			invalidateChatModels();
			await load();
		} catch (error) {
			const hold = imageNotReadyHold(error);
			toast.error(hold ? imageHoldText(hold) : t('configuration.changeFailed'));
		}
	}

	function providerName(id: number): string {
		return providers.find((provider) => provider.id === id)?.name ?? String(id);
	}

	function providerType(id: number | ''): string {
		return providers.find((provider) => provider.id === id)?.provider_type ?? 'unknown';
	}

	// 제목 요약 모델 지정/해제 — 최대 1개만 지정(백엔드가 단일 보장). 요약 호출은 시스템 부담.
	async function setTitleModel(m: Model) {
		try {
			const target = m.is_title_model ? null : m.id;
			await api.put('/api/v1/chat/admin/title-model', { model_id: target }, token, projectId);
			invalidateChatModels();
			models = models.map((x) => ({ ...x, is_title_model: x.id === target }));
			toast.success(target ? t('configuration.titleGenerationModelAssigned') : t('configuration.titleGenerationModelUnassigned'));
		} catch (e) {
			toast.error(e instanceof ApiError ? e.message : t('configuration.couldNotSetTheTitleGenerationModel'));
		}
	}
	function submitModelRecommendations(event: SubmitEvent) {
		event.preventDefault();
		void saveModelRecommendations();
	}

	async function saveModelRecommendations() {
		const selected: { model_id: number; fallback_group: string | null; rank: number }[] = [];
		for (const [idText, draft] of Object.entries(recommendationDrafts)) {
			const rawRank = String(draft.rank ?? '').trim();
			if (!rawRank) continue;
			const rank = Number(rawRank);
			const fallbackGroup = draft.fallbackGroup.trim() || null;
			if (!Number.isSafeInteger(rank) || rank < 1 || rank > 16 || (fallbackGroup !== null && !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(fallbackGroup))) {
				toast.error(t('configuration.modelRecommendationInvalid'));
				return;
			}
			selected.push({ model_id: Number(idText), fallback_group: fallbackGroup, rank });
		}
		selected.sort((a, b) => a.rank - b.rank || a.model_id - b.model_id);
		if (selected.length > 16 || new Set(selected.map((item) => item.rank)).size !== selected.length ||
			(defaultChatModelId !== null && !selected.some((item) => item.model_id === defaultChatModelId))) {
			toast.error(t('configuration.modelRecommendationInvalid'));
			return;
		}
		recommendationSaving = true;
		try {
			await api.put('/api/v1/chat/admin/model-recommendations', {
				items: selected.map(({ model_id, fallback_group }) => ({ model_id, fallback_group })),
				default_model_id: defaultChatModelId
			}, token, projectId);
			const ranks = new Map(selected.map((item, index) => [item.model_id, { rank: index + 1, fallback_group: item.fallback_group }]));
			models = models.map((model) => {
				const setting = ranks.get(model.id);
				return {
					...model,
					recommend_rank: setting?.rank ?? null,
					fallback_group: setting?.fallback_group ?? null,
					is_default_chat: model.id === defaultChatModelId
				};
			});
			invalidateChatModels();
			toast.success(t('configuration.modelRecommendationsSaved'));
		} catch (caught) {
			toast.error(caught instanceof ApiError ? caught.message : t('configuration.modelRecommendationSaveFailed'));
		} finally {
			recommendationSaving = false;
		}
	}

	$effect(() => {
		void registryScopeRevision;
		if (token && $authReady && !$projectSwitching) untrack(() => void load());
	});

	function invalidateRegistryOwner() {
		++accountScopeGeneration; ++registryScopeRevision; ++loadGeneration; ++billingRequestGeneration;
		providers = []; models = []; billingByProvider = {}; billingLoading = false; billingError = ''; loading = true; error = '';
		resetCreation(); editingKind = null; editingCapabilities = null; editingPrice = null; editingProvider = null;
		capSaving = false; priceSaving = false; providerSaving = false; addingProvider = false;
		clearProviderSecrets(); closeBillingKeyModal();
		++modelOrderGeneration; ++modelOrderRevision; pendingModelOrders.clear(); savedModelOrders.clear();
		modelOrderSaveTask = null; modelOrderSaving = false; modelOrderRecovering = false; modelOrderStatus = ''; modelOrderSaveError = '';
		selectedModelIds = {}; resetModelDrag();
	}
	const unsubscribeAuthScope = auth.subscribe((state) => {
		const identity = JSON.stringify([state.token, state.projectId, state.userId, state.sessionId, state.identityDomainId, state.domainId, state.isSystemAdmin, state.roles]);
		if (identity !== accountScopeIdentity) {
			accountScopeIdentity = identity;
			invalidateRegistryOwner();
			uncertainRegistrations = {};
		}
		const nextToken = state.token ?? undefined;
		const nextProjectId = state.projectId ?? undefined;
		if (discoveryScopeToken !== nextToken || discoveryScopeProjectId !== nextProjectId) {
			discoveryScopeToken = nextToken;
			discoveryScopeProjectId = nextProjectId;
			resetDiscovery();
			selectedModelIds = {};
			registeredProviderId = '';
			editingPrice = null;
			clearProviderSecrets();
			closeBillingKeyModal();
			editingProvider = null;
			++modelOrderGeneration;
			++modelOrderRevision;
			pendingModelOrders.clear();
			savedModelOrders.clear();
			modelOrderSaveTask = null;
			modelOrderRecovering = false;
			modelOrderSaving = false;
			modelOrderSaveError = '';
			modelOrderStatus = '';
			resetModelDrag();
		}
	});
	const stopRegistryReady = authReady.subscribe((ready) => {
		if (!ready) invalidateRegistryOwner();
	});
	const stopRegistrySwitching = projectSwitching.subscribe((switching) => {
		if (switching) invalidateRegistryOwner();
	});

	onDestroy(() => {
		destroyed = true;
		++loadGeneration;
		resetCreation();
		unsubscribeAuthScope();
		stopRegistryReady(); stopRegistrySwitching();
	});

	const inputCls =
		'w-full rounded-lg border border-[var(--color-line)] bg-[var(--color-surface-base)] px-3 py-2 text-sm text-[var(--color-ink-1)] focus:outline-none focus:border-[var(--color-accent)]';
	const cardCls = 'rounded-lg border border-[var(--color-line)] bg-[var(--color-surface-raised)]';
	const rowActionCls = 'text-[var(--color-ink-2)] hover:text-[var(--color-ink-0)] transition-colors';
</script>

<div class="min-w-0">
	<PageHeader
		breadcrumb={section === 'models' ? t('configuration.aiChatModelSettings') : section === 'tools' ? t('configuration.aiChatToolSettings') : t('configuration.aiProviderSettings')}
		title={section === 'models' ? t('configuration.modelSettings') : section === 'tools' ? t('configuration.toolSettings') : t('configuration.providerSettings')}
		subtitle={section === 'models'
			? t('configuration.manageProviderModelsPricingAndTheConversationTitleModel')
			: section === 'tools'
				? t('configuration.manageMcpServersSkillsAndCustomHttpTools')
				: t('configuration.providerSettingsDescription')}
	/>

	{#if error}
		<div
			class="mb-4 rounded-lg border border-[var(--color-state-danger)]/40 bg-[var(--color-state-danger)]/10 px-4 py-3 text-sm text-[var(--color-state-danger)]"
		>
			{error}
		</div>
	{/if}

	{#if section === 'providers'}
	<!-- 프로바이더 -->
	<section class="mb-8">
		<h3 class="mb-3 text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.llmProviders')}</h3>
		<div class="{cardCls} mb-4 p-5">
			<div class="grid grid-cols-1 gap-3 md:grid-cols-2">
				<Field label={t('configuration.name')} for="provider-name" required error={providerCreateAttempted && !pName.trim() ? t('pricing.nameRequired') : undefined}>
					<TextInput id="provider-name" placeholder={t('configuration.eGOpenaiProd')} bind:value={pName} required ariaInvalid={providerCreateAttempted && !pName.trim()} />
				</Field>
				<Field label={t('configuration.connectionMethod')} for="provider-type" required>
					<SelectInput id="provider-type" bind:value={pType} onchange={handleProviderChoiceChange}>
						{#each PROVIDER_TYPES as pt (pt.value)}
							<option value={pt.value}>{pt.label}</option>
						{/each}
					</SelectInput>
				</Field>
				<Field label={t('pricing.apiProviderLabel')} for="provider-api-provider" required help={QUALIFIER_HELP} error={pApiProvider || providerCreateAttempted ? qualifierError(pApiProvider) : undefined}>
					<TextInput id="provider-api-provider" bind:value={pApiProvider} required maxlength={40} ariaInvalid={Boolean(qualifierError(pApiProvider))} />
				</Field>
				<Field label={t('pricing.providerOrder')} for="provider-sort-order" required help={ORDER_HELP} error={pSortOrder || providerCreateAttempted ? orderError(pSortOrder) : undefined}>
					<TextInput id="provider-sort-order" inputmode="numeric" bind:value={pSortOrder} required ariaInvalid={Boolean(orderError(pSortOrder))} />
				</Field>
				{#if !isSubscriptionChoice}
					{#if isCompatibleChoice}
					<Field label={nativeT('compatible.baseUrl')} for="provider-api-base" required help={nativeT('compatible.baseHelp')} error={providerCreateAttempted ? compatibleBaseError(pApiBase, selectedProviderChoice.providerType) : undefined}>
						<TextInput id="provider-api-base" type="url" placeholder="https://api.example.com/v1" bind:value={pApiBase} required ariaInvalid={providerCreateAttempted && Boolean(compatibleBaseError(pApiBase, selectedProviderChoice.providerType))} />
					</Field>
					{/if}
					<Field label={t('configuration.apiKey')} for="provider-api-key">
						<TextInput id="provider-api-key" type="password" placeholder={t('configuration.apiKey')} bind:value={pApiKey} />
					</Field>
				{/if}
			</div>
			{#if isSubscriptionChoice}
				{#snippet rich2markup1(text: string)}<a class="underline" href={selectedProviderChoice.authMode === 'chatgpt_device' ? 'https://help.openai.com/en/articles/11369540-codex-in-chatgpt' : 'https://support.anthropic.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan'} target="_blank" rel="noreferrer">{text}</a>{/snippet}
				<Alert tone="warning" title={t('configuration.experimental')} class="mt-4">
					<RichText segments={t.rich('configuration.sharedSubscriptionPolicy')} tags={{ markup1: rich2markup1 }} />
				</Alert>
			{:else if isCompatibleChoice}
				<Alert tone="info" class="mt-4">{nativeT('compatible.help')}</Alert>
			{:else if selectedProviderChoice.providerType === 'perplexity'}
				{#snippet rich4markup1(text: string)}<code>{text}</code>{/snippet}
				{#snippet rich4markup2(text: string)}<code>{text}</code>{/snippet}
				<Alert tone="info" title={t('configuration.perplexityApiBaseUrl')} class="mt-4">
					<RichText segments={t.rich('configuration.perplexityApiBaseGuidance')} tags={{ markup1: rich4markup1, markup2: rich4markup2 }} />
				</Alert>
			{:else}
				<p class="mt-2 text-xs text-[var(--color-ink-2)]">
					{t('configuration.providerAdapterFormat')}
				</p>
			{/if}
			{#if providerCreateError}<Alert tone="danger" class="mt-3">{providerCreateError}</Alert>{/if}
			<div class="mt-3 flex justify-end">
				<Button onclick={addProvider} disabled={addingProvider} ariaBusy={addingProvider}>
					{#if addingProvider}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{addingProvider ? t('configuration.adding') : t('configuration.addProvider')}
				</Button>
			</div>
		</div>

		{#if loading}
			<LoadingState variant="section" label={t('configuration.loadingProviders')} />
		{:else if providers.length === 0}
			<EmptyState headline={t('configuration.noProvidersRegistered')} class="py-4 [&_.motion-enter]:animate-none" />
		{:else}
			<div class="mb-3 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
				<div>
					<h4 class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.usageAndCreditStatus')}</h4>
					<p class="mt-1 text-xs text-[var(--color-ink-2)]">{t('configuration.theLumenLedgerIsShownSeparatelyFromOfficialProvider')}</p>
				</div>
				<Button variant="outline" size="sm" disabled={billingLoading} ariaBusy={billingLoading} onclick={() => void loadProviderBilling({ fresh: true })}>
					{#if billingLoading}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{billingLoading ? t('configuration.fetching') : t('configuration.refreshAll')}
				</Button>
			</div>
			{#if billingError}
				<Alert tone="warning" title={t('configuration.couldNotLoadBillingStatus')} class="mb-3">{t('configuration.billingFailureSettingsAvailable', { v0: billingError })}</Alert>
			{/if}
			<div class="space-y-2">
				{#each providers as p (p.id)}
					{@const billing = billingByProvider[p.id]}
					<div class="{cardCls} px-4 py-3" data-provider-id={p.id}>
						<div class="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
							<div class="min-w-0">
								<div class="flex flex-wrap items-center gap-2">
									<span class="truncate text-sm font-medium text-[var(--color-ink-1)]">{p.name}</span>
									<Pill tone={p.is_active ? 'success' : 'neutral'} size="xs">{p.is_active ? t('configuration.active') : t('configuration.inactive')}</Pill>
									{#if providerAuthMode(p) === 'api_key'}
									{#if supportsBillingAdminKey(p)}
										<Pill tone={p.has_billing_admin_key ? 'info' : 'neutral'} size="xs">{p.has_billing_admin_key ? t('configuration.usageKeyConfigured') : t('configuration.noUsageKey')}</Pill>
									{/if}
									{:else}
										<Pill tone="warning" size="xs">{t('configuration.experimental')}</Pill>
									{/if}
									<Pill tone="neutral" size="xs">{t('pricing.connection', { type: p.provider_type })}</Pill>
									{#if p.provider_family}<Pill tone="neutral" size="xs">{nativeT(p.provider_family === 'native' ? 'family.native' : 'family.compatible')}</Pill>{/if}
								</div>
								<p class="mt-1 break-all text-xs text-[var(--color-ink-2)]"><RichText segments={t.rich('pricing.providerMetadata', { provider: p.api_provider, order: formatNumber(p.sort_order ?? 0) })} /></p>
								{#if p.api_base}
									<div class="mt-1 truncate text-xs text-[var(--color-ink-2)]">{p.api_base}</div>
								{/if}
							</div>
							<div class="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs sm:justify-end">
								<Button variant="outline" size="sm" onclick={() => openProviderEditor(p)}>{t('pricing.editDisplay')}</Button>
								<ProviderAccountsPanel bind:this={accountPanels[p.id]} provider={p} {token} {projectId} onupdated={() => { invalidateChatModels(); return load({ freshBilling: true, preserveRows: true }); }} />
								{#if providerAuthMode(p) === 'api_key' && supportsBillingAdminKey(p)}
									<button class={rowActionCls} onclick={() => openBillingKeyModal(p)}>{p.has_billing_admin_key ? t('configuration.changeUsageKey') : t('configuration.setUsageKey')}</button>
								{/if}
								<button class={rowActionCls} onclick={() => toggleProvider(p)}>{p.is_active ? t('configuration.deactivate') : t('configuration.activate')}</button>
								<button class="text-[var(--color-state-danger)] transition-opacity hover:opacity-80" onclick={() => deleteProvider(p.id)}>{t('configuration.delete')}</button>
							</div>
						</div>

						<div class="mt-3 border-t border-[var(--color-line)] pt-3">
							<div class="flex flex-wrap items-center gap-2">
								<span class="text-xs font-semibold text-[var(--color-ink-1)]">{t('configuration.usageBillingStatus')}</span>
								{#if billing?.status === 'available'}
									<Pill tone="success" size="xs">{availableBillingLabel(billing.capability)}</Pill>
								{:else if billing?.status === 'unavailable'}
									<Pill tone="warning" size="xs">{t('configuration.providerLookupFailed')}</Pill>
								{:else if billing?.status === 'unsupported'}
									<Pill tone="neutral" size="xs">{t('configuration.checkOfficialConsole')}</Pill>
								{/if}
							</div>

							{#if billingLoading && !billing}
								<LoadingState variant="inline" label={t('configuration.fetchingUsageAndBillingStatus')} class="mt-2 text-xs text-ink-2" />
							{:else if !billing}
								<p class="mt-2 text-xs text-[var(--color-ink-2)]">{t('configuration.noBillingStatusToDisplayUseRefreshAllTo')}</p>
							{:else}
								{@const billingUrl = safeExternalUrl(billing.billing_url)}
								{@const usageUrl = safeExternalUrl(billing.usage_url)}
								{@const credit = providerCreditState(billing)}
								<div class="mt-3 rounded-lg border border-[var(--color-line)] bg-[var(--color-surface-base)] p-3">
									<div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
										<div class="min-w-0">
											<div class="flex flex-wrap items-center gap-2">
												<span class="text-xs font-semibold text-[var(--color-ink-1)]">{t('configuration.accountCredits')}</span>
												{#if credit.kind === 'account_balance'}
													<Pill tone={credit.isAvailable ? 'success' : 'warning'} size="xs">{t('configuration.officialAccountBalance')}</Pill>
												{:else if credit.kind === 'api_key_limit'}
													<Pill tone="info" size="xs">{t('configuration.apiKeyLimit')}</Pill>
												{:else if credit.kind === 'unavailable'}
													<Pill tone="warning" size="xs">{t('configuration.lookupFailed')}</Pill>
												{:else}
													<Pill tone="neutral" size="xs">{t('configuration.officialApiLookupUnsupported')}</Pill>
												{/if}
											</div>
											{#if credit.kind === 'unavailable' || credit.kind === 'unsupported'}
												<p class="mt-2 text-xs leading-relaxed text-[var(--color-ink-2)]">{t('configuration.balanceNotEstimated', { v0: credit.message })}</p>
											{:else if credit.kind === 'api_key_limit'}
												<p class="mt-2 text-xs leading-relaxed text-[var(--color-ink-2)]">{t('configuration.theSpendingLimitOpenrouterReportsForTheCurrentApi')}</p>
											{/if}
										</div>
										{#if billingUrl}
											<Button variant="outline" size="sm" href={billingUrl} target="_blank">{t('configuration.addCreditsBilling')}</Button>
										{/if}
									</div>

									{#if credit.kind === 'account_balance'}
										{#if credit.balances.length === 0}
											<p class="mt-3 text-xs text-[var(--color-ink-2)]">{t('configuration.theProviderReturnedNoBalanceEntries')}</p>
										{:else}
											{#each credit.balances as balance (balance.currency)}
												<div class="mt-3">
													<div class="mb-2 flex items-center justify-between gap-2">
														<span class="text-xs font-medium text-[var(--color-ink-2)]">DeepSeek {balance.currency}</span>
														<Pill tone={credit.isAvailable ? 'success' : 'warning'} size="xs">{credit.isAvailable ? t('configuration.available') : t('configuration.insufficientBalance')}</Pill>
													</div>
													<div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
														<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.currentAccountBalance')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{formatBillingAmount(balance.total)} {balance.currency}</div></div>
														<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.purchasedCredits')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{formatBillingAmount(balance.purchased)} {balance.currency}</div></div>
														<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.grantedCredits')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{formatBillingAmount(balance.granted)} {balance.currency}</div></div>
													</div>
												</div>
											{/each}
										{/if}
									{:else if credit.kind === 'api_key_limit'}
										<div class="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.remainingApiKeyAllowance')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{credit.remaining === null ? t('configuration.unlimited') : `$${formatBillingAmount(credit.remaining)}`}</div></div>
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.apiKeySpendingLimit')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{credit.limit === null ? t('configuration.unlimited') : `$${formatBillingAmount(credit.limit)}`}</div></div>
										</div>
										<p class="mt-2 text-xs text-[var(--color-ink-2)]">{credit.isFreeTier ? t('configuration.freeTierKey') : t('configuration.paidCreditKey')}</p>
									{/if}
								</div>

								<div class="mt-3 grid grid-cols-2 gap-2 lg:grid-cols-4">
									<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3">
										<div class="text-xs text-[var(--color-ink-2)]">{t('configuration.lumenSpendThisMonth')}</div>
										<div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(billing.local_usage.raw_cost.monthly)}</div>
									</div>
									<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3">
										<div class="text-xs text-[var(--color-ink-2)]">{t('configuration.totalLumenSpend')}</div>
										<div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(billing.local_usage.raw_cost.total)}</div>
									</div>
									<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3">
										<div class="text-xs text-[var(--color-ink-2)]">{t('configuration.requestsThisMonth')}</div>
										<div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{t('configuration.requestCount', { v0: Number(billing.local_usage.requests.monthly) })}</div>
									</div>
									<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3">
										<div class="text-xs text-[var(--color-ink-2)]">{t('configuration.tokensThisMonth')}</div>
										<div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{formatBillingAmount(billing.local_usage.tokens.monthly)}</div>
									</div>
								</div>
								<p class="mt-2 text-xs tabular-nums text-[var(--color-ink-2)]">{t('configuration.lumenLedgerDailyWeekly', { v0: formatBillingAmount(billing.local_usage.raw_cost.daily), v1: formatBillingAmount(billing.local_usage.raw_cost.weekly) })}</p>

								{#if billing.status === 'unavailable' && credit.kind !== 'unavailable'}
									<Alert tone="warning" title={t('configuration.providerUsageLookupFailed')} class="mt-3">{billingFailureLabel(billing.reason)}</Alert>
								{:else if (billing.capability === 'openai_admin_usage' || billing.capability === 'anthropic_admin_usage') && billing.provider_usage}
									{@const providerUsage = billing.provider_usage}
									<div class="mt-3">
										<div class="mb-2 text-xs font-semibold text-[var(--color-ink-2)]">{t('configuration.organizationUsage', { v0: billing.capability === 'openai_admin_usage' ? 'OpenAI' : 'Anthropic' })}</div>
										<div class="grid grid-cols-2 gap-2 lg:grid-cols-4">
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.officialCostThisMonth')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(providerUsage.cost?.monthly ?? null)}</div></div>
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.officialCostThisWeek')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(providerUsage.cost?.weekly ?? null)}</div></div>
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.officialRequestsThisMonth')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{providerUsage.requests ? t('configuration.officialRequestCount', { value: formatBillingAmount(providerUsage.requests.monthly), count: Number(providerUsage.requests.monthly) }) : formatBillingAmount(null)}</div></div>
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.officialTokensThisMonth')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">{formatBillingAmount(providerUsage.tokens?.monthly ?? null)}</div></div>
										</div>
										<p class="mt-2 text-xs tabular-nums text-[var(--color-ink-2)]">{t('configuration.officialOrganizationDaily', { v0: formatBillingAmount(providerUsage.cost?.daily ?? null), v1: formatBillingAmount(providerUsage.tokens?.daily ?? null) })}</p>
										{#if billing.reason === 'partial_provider_data'}
											<Alert tone="warning" title={t('configuration.onlySomeOfficialReportsAvailable')} class="mt-3">{t('configuration.oneCostOrUsageReportCouldNotBeRetrieved')}</Alert>
										{/if}
									</div>
								{:else if billing.capability === 'openrouter_key' && billing.status === 'available'}
									<div class="mt-3">
										<div class="mb-2 text-xs font-semibold text-[var(--color-ink-2)]">{t('configuration.openrouterProviderUsage')}</div>
										<div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.providerSpendThisMonth')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(billing.usage_monthly)}</div></div>
											<div class="rounded-lg bg-[var(--color-surface-sunken)] p-3"><div class="text-xs text-[var(--color-ink-2)]">{t('configuration.totalProviderSpend')}</div><div class="mt-1 font-medium tabular-nums text-[var(--color-ink-1)]">${formatBillingAmount(billing.usage_total)}</div></div>
										</div>
										<p class="mt-2 text-xs text-[var(--color-ink-2)]">{t('configuration.providerDailyWeekly', { v0: formatBillingAmount(billing.usage_daily), v1: formatBillingAmount(billing.usage_weekly) })}</p>
									</div>
								{/if}

								{#if usageUrl && usageUrl !== billingUrl}
									<div class="mt-3 flex flex-wrap gap-2">
										<Button variant="ghost" size="sm" href={usageUrl} target="_blank">{t('configuration.providerUsage')}</Button>
									</div>
								{/if}
							{/if}
						</div>
					</div>
				{/each}
			</div>
		{/if}
	</section>
	{/if}

	{#if section === 'providers'}
		<FormModal open={editingProvider !== null} title={t('pricing.providerDisplay')} onClose={() => { if (!providerSaving) editingProvider = null; }} onSubmit={saveProviderMetadata} submitLabel={t('configuration.save')} submitting={providerSaving}>
			<div class="space-y-4">
				<p class="text-sm text-[var(--color-ink-2)]">{t('pricing.connectionMethod')}<Pill tone="neutral">{editingProvider?.provider_type}</Pill></p>
				<p class="text-xs text-[var(--color-ink-2)]">{t('pricing.metadataScope')}</p>
				<Alert tone="warning" title={t('pricing.qualifierWarningTitle')}>{t('pricing.qualifierWarning')}</Alert>
				<Field label={t('pricing.displayName')} for="provider-edit-name" required error={providerEditAttempted && !editProviderName.trim() ? t('pricing.nameRequired') : undefined}>
					<TextInput id="provider-edit-name" bind:value={editProviderName} required disabled={providerSaving} ariaInvalid={providerEditAttempted && !editProviderName.trim()} />
				</Field>
				<Field label={t('pricing.apiProviderLabel')} for="provider-edit-api-provider" required help={QUALIFIER_HELP} error={editApiProvider || providerEditAttempted ? qualifierError(editApiProvider) : undefined}>
					<TextInput id="provider-edit-api-provider" bind:value={editApiProvider} required maxlength={40} disabled={providerSaving} ariaInvalid={Boolean(qualifierError(editApiProvider))} />
				</Field>
				<Field label={t('pricing.providerOrder')} for="provider-edit-sort-order" required help={ORDER_HELP} error={editProviderOrder || providerEditAttempted ? orderError(editProviderOrder) : undefined}>
					<TextInput id="provider-edit-sort-order" inputmode="numeric" bind:value={editProviderOrder} required disabled={providerSaving} ariaInvalid={Boolean(orderError(editProviderOrder))} />
				</Field>
				{#if editingProvider?.provider_family === 'compatible'}
					<p class="text-xs text-ink-2">{nativeT('compatible.protocol')}: {editingProvider.provider_type}</p>
					<Field label={nativeT('compatible.baseUrl')} for="provider-edit-api-base" required help={nativeT('compatible.baseHelp')} error={providerEditAttempted ? compatibleBaseError(editApiBase, editingProvider.provider_type) : undefined}>
						<TextInput id="provider-edit-api-base" type="url" bind:value={editApiBase} required disabled={providerSaving} ariaInvalid={providerEditAttempted && Boolean(compatibleBaseError(editApiBase, editingProvider.provider_type))} />
					</Field>
				{/if}
				{#if providerEditError}<Alert tone="danger">{providerEditError}</Alert>{/if}
			</div>
			{#snippet actions()}
				<Button variant="secondary" disabled={providerSaving} onclick={() => (editingProvider = null)}>{t('configuration.cancel')}</Button>
				<Button onclick={saveProviderMetadata} disabled={providerSaving} ariaBusy={providerSaving}>{#if providerSaving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{providerSaving ? t('configuration.saving') : t('configuration.save')}</Button>
			{/snippet}
		</FormModal>

		<FormModal
			bind:open={billingKeyModalOpen}
			title={t('configuration.organizationUsageAdminKey')}
			onClose={closeBillingKeyModal}
			onSubmit={saveBillingAdminKey}
			submitLabel={billingKeyProvider?.has_billing_admin_key ? t('configuration.changeKey') : t('configuration.setKey')}
			submitting={billingKeyBusy}
		>
			<div class="space-y-4">
				<p class="text-sm text-[var(--color-ink-2)]">
					{t('configuration.billingAdminOrganizationReport', { v0: billingKeyProvider?.name ?? '', v1: billingKeyProvider?.provider_type === 'anthropic' ? 'Anthropic Admin API' : 'OpenAI Admin API' })}
				</p>
				<Alert tone="info" title={t('configuration.storedSeparatelyFromTheInferenceKey')}>
					{t('configuration.thisKeyIsUsedOnlyToRetrieveOrganizationUsage')}
				</Alert>
				<Field
					label={billingKeyProvider?.provider_type === 'anthropic' ? t('configuration.anthropicAdminApiKey') : t('configuration.openaiAdminApiKey')}
					for="provider-billing-admin-key"
					help={billingKeyProvider?.has_billing_admin_key ? t('configuration.enterANewKeyToReplaceTheExistingOne') : t('configuration.enterASeparateKeyWithOrganizationAdminPermissions')}
				>
					<TextInput id="provider-billing-admin-key" type="password" placeholder={billingKeyProvider?.has_billing_admin_key ? t('configuration.newKeyOrLeaveBlankToRemove') : t('configuration.adminApiKey')} bind:value={billingAdminKey} />
				</Field>
			</div>
			{#snippet actions()}
				<Button variant="secondary" disabled={billingKeyBusy} onclick={closeBillingKeyModal}>{t('configuration.cancel')}</Button>
				<Button onclick={saveBillingAdminKey} disabled={billingKeyBusy} ariaBusy={billingKeyBusy}>{#if billingKeyBusy}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{billingKeyBusy ? t('configuration.saving') : billingKeyProvider?.has_billing_admin_key ? t('configuration.changeKey') : t('configuration.setKey')}</Button>
			{/snippet}
		</FormModal>

	{/if}

	{#if section === 'models'}
	<!-- 모델 -->
	<section>
		<h2 class="mb-1 text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.models')}</h2>
		<p class="mb-3 text-xs text-[var(--color-ink-2)]">
			{t('configuration.apiModelIdsAreUsedForExternalOpenaiAnd')}
		</p>
		<form id="model-recommendations-form" action="/admin/chat/models" method="post" class="mb-5 border-y border-[var(--color-line)] py-3" aria-labelledby="model-recommendations-title" onsubmit={submitModelRecommendations}>
			<div class="mb-3 flex flex-wrap items-start justify-between gap-3">
				<div>
					<h3 id="model-recommendations-title" class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.modelRecommendationsTitle')}</h3>
					<p class="mt-1 text-xs text-[var(--color-ink-2)]">{t('configuration.modelRecommendationsHelp')}</p>
				</div>
				<Button type="submit" disabled={loading || recommendationSaving} ariaBusy={recommendationSaving}>
					{#if recommendationSaving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
					{recommendationSaving ? t('configuration.saving') : t('configuration.saveModelRecommendations')}
				</Button>
			</div>
			<div class="hidden grid-cols-[minmax(0,1fr)_6rem_minmax(8rem,0.7fr)_minmax(10rem,1fr)] items-center gap-3 border-b border-[var(--color-line)] pb-2 text-xs font-semibold text-[var(--color-ink-2)] md:grid">
				<span>{t('configuration.models')}</span>
				<span>{t('configuration.modelRecommendationRank')}</span>
				<span>{t('configuration.fallbackGroup')}</span>
				<span>{t('configuration.defaultChatModel')}</span>
			</div>
			{#each models.filter((model) => (model.model_kind ?? 'text') === 'text' && model.is_active) as model (model.id)}
				<div class="grid grid-cols-1 gap-3 border-b border-[var(--color-line)] py-3 last:border-b-0 md:grid-cols-[minmax(0,1fr)_6rem_minmax(8rem,0.7fr)_minmax(10rem,1fr)] md:items-center">
					<span class="min-w-0 break-words text-sm text-[var(--color-ink-1)]">{displayModelTitle(model)}</span>
					<div><label class="mb-1 block text-xs text-[var(--color-ink-2)] md:sr-only" for="model-recommend-rank-{model.id}">{t('configuration.modelRecommendationRank')} · {displayModelTitle(model)}</label><TextInput id="model-recommend-rank-{model.id}" name="recommend_rank_{model.id}" type="text" inputmode="numeric" maxlength={2} pattern="[1-9]|1[0-6]" bind:value={recommendationDrafts[model.id].rank} disabled={recommendationSaving} /></div>
					<div><label class="mb-1 block text-xs text-[var(--color-ink-2)] md:sr-only" for="model-fallback-group-{model.id}">{t('configuration.fallbackGroup')} · {displayModelTitle(model)}</label><TextInput id="model-fallback-group-{model.id}" name="fallback_group_{model.id}" maxlength={64} bind:value={recommendationDrafts[model.id].fallbackGroup} disabled={recommendationSaving} /></div>
					<label class="flex min-h-11 items-center gap-2 text-sm text-[var(--color-ink-1)]">
						<input type="radio" name="default-chat-model" value={model.id} bind:group={defaultChatModelId} disabled={recommendationSaving} />
						<span>{t('configuration.defaultChatModel')}</span>
					</label>
				</div>
			{/each}
		</form>
		<div class="mb-4 flex flex-wrap items-end justify-between gap-3">
			<Button onclick={openCreation} disabled={loading || providers.length === 0 || modelOrderBusy}>{t('configuration.addModel')}</Button>
		</div>

		{#snippet activeModelsPanel(kind: ModelKindTab)}
			<h3 class="mt-3 mb-2 text-sm font-semibold text-[var(--color-ink-1)]">{modelKindLabel(kind)} · {formatNumber(providerKindCounts.get(kind) ?? 0)}</h3>
			{#each visibleModelsByProvider as [providerId, allSiblings] (providerId)}
				{@const siblings = allSiblings.filter((model) => registeredModelKind(model) === kind)}
				{#if siblings.length}
				<ul class="space-y-2" aria-label={`${providerName(providerId)} · ${modelKindLabel(kind)}`} aria-busy={modelOrderSaving}>
				{#each siblings as m, siblingIndex (m.id)}
					{@const catalogPriced = m.price_origin === 'native_catalog'}
					<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
					<li
						class="{cardCls} model-card flex flex-col items-stretch gap-3 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
						data-model-id={m.id}
						draggable={!modelOrderBusy && siblings.length > 1}
						data-dragging={draggedModelId === m.id}
						data-drop-edge={modelDropTarget?.id === m.id ? modelDropTarget.edge : undefined}
						aria-describedby="model-reorder-help"
						ondragstart={(event) => startModelDrag(event, m)}
						onpointerdown={(event) => handleModelPointerDown(event, m)}
						onmousedown={(event) => handleModelPointerDown(event, m)}
						ondragover={(event) => allowModelDrop(event, m)}
						ondragleave={(event) => { if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) modelDropTarget = null; }}
						ondrop={(event) => dropModel(event, m)}
						ondragend={resetModelDrag}
					>
						<div class="flex min-w-0 items-start gap-3">
							<div class="flex shrink-0 flex-col items-center text-[var(--color-ink-3)]" role="group" aria-label={t('pricing.moveModelOrder', { name: displayModelTitle(m) })}>
								<svg class="mb-1 h-5 w-5" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="9" cy="5" r="1.5" /><circle cx="15" cy="5" r="1.5" /><circle cx="9" cy="12" r="1.5" /><circle cx="15" cy="12" r="1.5" /><circle cx="9" cy="19" r="1.5" /><circle cx="15" cy="19" r="1.5" /></svg>
								<span data-model-move="up"><Button variant="ghost" size="xs" class="!h-11 !w-11 !p-0" ariaLabel={t('pricing.moveModelUp', { name: displayModelTitle(m) })} title={t('pricing.moveUp')} disabled={modelOrderBusy || siblingIndex === 0} onclick={() => moveModel(m, 'up')}><svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m6 12 6-6 6 6M12 6v12" /></svg></Button></span>
								<span data-model-move="down"><Button variant="ghost" size="xs" class="!h-11 !w-11 !p-0" ariaLabel={t('pricing.moveModelDown', { name: displayModelTitle(m) })} title={t('pricing.moveDown')} disabled={modelOrderBusy || siblingIndex === siblings.length - 1} onclick={() => moveModel(m, 'down')}><svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m6 12 6 6 6-6M12 6v12" /></svg></Button></span>
							</div>
							<input class="mt-0.5 shrink-0" type="checkbox" disabled={deletingBulk || modelOrderSaving} bind:checked={selectedModelIds[m.id]} aria-label={t('configuration.selectModel', { v0: m.display_name || publicModelName(m) })} />
							<div class="min-w-0 flex-1">
							<div class="flex flex-wrap items-center gap-2 [&_.pill]:max-w-full [&_.pill]:!whitespace-normal [&_.pill]:!break-words">
								<span class="truncate text-sm font-medium text-[var(--color-ink-1)]">{displayModelTitle(m)}</span>
							<Pill tone={m.is_active ? 'success' : 'neutral'} size="xs">{(m.model_kind ?? 'text') === 'text' ? (m.is_active ? t('configuration.activeSaved') : t('configuration.inactiveSaved')) : (m.is_active ? t('configuration.adminEnabledExecutionSeparate') : t('configuration.adminDisabledSaved'))}</Pill>
							<Pill tone="neutral" size="xs">{modelKindLabel(m.model_kind ?? 'text')}</Pill>
							{#if m.provider_family}<Pill tone="neutral" size="xs">{nativeT(m.provider_family === 'native' ? 'family.native' : 'family.compatible')}</Pill>{/if}
							<Pill tone={m.price_origin === 'manual' ? 'success' : catalogPriced ? 'accent' : 'neutral'} size="xs">{nativeT(m.price_origin === 'manual' ? 'price.manual' : catalogPriced ? 'price.nativeCatalog' : 'price.unpriced')}</Pill>
								{#if m.catalog_version}<span class="text-xs text-ink-2">{nativeT('catalog.version', { version: m.catalog_version })}</span>{/if}
								{#if m.is_title_model}
									<span class="rounded bg-[var(--color-accent)]/15 px-1.5 py-0.5 text-xs text-[var(--color-accent)]">
										{t('configuration.titleGeneration')}
									</span>
								{/if}
							{#if (m.model_kind ?? 'text') === 'text'}
								<Pill tone={m.effective_input_price_per_million != null && m.effective_output_price_per_million != null ? 'accent' : 'warning'} size="xs">
									{m.effective_input_price_per_million != null && m.effective_output_price_per_million != null ? t('configuration.defaultTextRatesShown') : t('configuration.pricingUnverified')}
								</Pill>
								<Pill tone={capabilityState(m) === 'unknown' ? 'neutral' : 'accent'} size="xs">{capabilityStatus(m)}</Pill>
								<ModelCapabilityBadges caps={m.capabilities || m.effective_capabilities} size="xs" />
								{#if m.domain_billing}
									{@const billingBlock = modelBillingReason(m)}
									<Pill tone={billingBlock ? 'warning' : 'success'} size="xs">{billingBlock ? studioT('modelBilling.statusBlocked', { reason: billingBlock }) : studioT('modelBilling.statusReady')}</Pill>
								{/if}
							{:else}
								{@const configured = inputTokenOnly(m.model_kind) ? m.effective_input_price_per_million != null : hasMediaPrices(effectiveMediaPricing(m))}
								<Pill tone={configured ? 'accent' : 'warning'} size="xs">{configured ? t('configuration.mediaRatesConfigured') : t('configuration.mediaRatesUnset')}</Pill>
								<Pill tone={mediaBlockReason(m) ? 'warning' : 'success'} size="xs">{mediaBlockReason(m) ?? mediaReadyLabel()}</Pill>
							{/if}
							</div>
							{#if (m.model_kind ?? 'text') === 'text' && m.domain_billing?.ready === false}
								<div class="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--color-ink-2)]" data-testid="model-domain-billing-hint">
									{#if m.domain_billing.reason_code === 'context_limit_unknown'}
										<span>{studioT('modelBilling.contextHint')}</span>
										<Button variant="ghost" size="xs" disabled={modelOrderSaving} onclick={() => openCapabilityEditor(m)}>{studioT('modelBilling.contextAction')}</Button>
									{:else if m.domain_billing.reason_code === 'pricing_unavailable'}
										<Button variant="ghost" size="xs" disabled={modelOrderSaving} onclick={() => openPriceEditor(m)}>{studioT('modelBilling.pricingAction')}</Button>
									{:else if m.domain_billing.reason_code === 'output_budget_unenforced'}
										<span>{studioT('modelBilling.outputHint')}</span>
									{/if}
								</div>
							{/if}
							<div class="mt-0.5 text-xs text-ink-2">
								<div class="break-all"><RichText segments={t.rich('pricing.apiIdentity', { id: publicModelName(m), provider: m.api_provider })} /></div>
								{#if m.model_name !== publicModelName(m)}
									<div class="mt-0.5 break-all">{#snippet rich103markup1(text: string)}<code class="font-mono">{text}</code>{/snippet}<RichText segments={t.rich('configuration.internalRoutingIdentifier', { v0: m.model_name })} tags={{ markup1: rich103markup1 }} /></div>
								{/if}
								<div class="mt-0.5">{t('pricing.displayOrder', { order: formatNumber(m.sort_order ?? 0) })}</div>
								{#if m.catalog_entry}<div class="mt-1 text-xs text-ink-2">{nativeT('catalog.verified', { date: m.catalog_entry.verified_at })}</div><div class="flex flex-wrap gap-2">{#each m.catalog_entry.source_urls as source (source)}{#if catalogSourceUrl(source)}<a class="break-all underline" href={catalogSourceUrl(source)} target="_blank" rel="noreferrer">{nativeT('catalog.source')}</a>{/if}{/each}</div>{/if}
							</div>
							<div class="mt-1 text-xs text-[var(--color-ink-2)]">
								{#if m.model_kind === 'decision'}
									{t('configuration.input')}: {displayPrice(m.effective_input_price_per_million)} {t('configuration.usd1mTokens')}
								{:else}
									{t((m.model_kind ?? 'text') === 'text' ? 'configuration.inputOutputPriceSummary' : 'pricing.mediaTextSummary', (m.model_kind ?? 'text') === 'text' ? { v0: displayPrice(m.effective_input_price_per_million), v1: displayPrice(m.effective_output_price_per_million) } : { input: displayPrice(m.effective_input_price_per_million ?? m.input_price_per_million), output: displayPrice(m.effective_output_price_per_million ?? m.output_price_per_million) })}
								{/if}
							</div>
							{#if m.model_kind === 'decision'}
								<p class="text-xs text-ink-2">{t('pricing.decisionInputOnly')}</p>
							{:else if !cachePricingSupported(m)}
								<div class="mt-0.5 text-xs text-[var(--color-ink-2)]" data-testid="model-cache-prices">
									{t('configuration.cacheRatesUnsupportedThisLumenVersionDoesNotAccept')}
								</div>
							{:else if cachePriceState(m) === 'none'}
								<div class="mt-0.5 text-xs text-[var(--color-ink-2)]" data-testid="model-cache-prices">
									{nativeT('price.cacheHelp')}
								</div>
							{:else}
								<div class="mt-0.5 text-xs tabular-nums text-[var(--color-ink-2)]" data-testid="model-cache-prices">
									{nativeT('price.cacheSummary', { read: formatCachePrice(m.effective_cache_read_price_per_million ?? m.cache_read_price_per_million), write: formatCachePrice(m.effective_cache_write_price_per_million ?? m.cache_write_price_per_million), long: formatCachePrice(m.effective_cache_write_1h_price_per_million ?? m.cache_write_1h_price_per_million) })}
								</div>
							{/if}
							{#if (m.model_kind ?? 'text') !== 'text' || effectiveMediaPricing(m)?.token_rates}
								<div class="mt-1 break-words text-xs text-[var(--color-ink-2)]" data-testid="model-media-prices">{mediaPriceSummary(effectiveMediaPricing(m))}</div>
								{#if (m.model_kind ?? 'text') !== 'text'}<div class="mt-0.5 text-xs text-[var(--color-ink-2)]">{t('configuration.mediaCapabilityExecutionWarning', { v0: mediaCapability(m) })}</div>{/if}
							{/if}
						</div>
						</div>
						<div class="flex flex-wrap items-center justify-end gap-x-3 gap-y-2 border-t border-[var(--color-line)] pt-3 text-xs sm:shrink-0 sm:border-t-0 sm:pt-0">
							{#if (m.model_kind ?? 'text') === 'text'}
								<button class={rowActionCls} disabled={modelOrderSaving} onclick={() => setTitleModel(m)}>
									{m.is_title_model ? t('configuration.unassignTitleModel') : t('configuration.assignTitleModel')}
								</button>
							{/if}
							<button class={rowActionCls} disabled={modelOrderSaving} onclick={() => openPriceEditor(m)}>{t('configuration.editPricing')}</button>
							<Button variant="ghost" size="xs" disabled={modelOrderSaving} onclick={() => (editingKind = m)}>{t('pricing.editKind')}</Button>
							{#if (m.model_kind ?? 'text') === 'text'}<Button variant="ghost" size="xs" disabled={modelOrderSaving} onclick={() => openCapabilityEditor(m)}>{t('configuration.editCapabilities')}</Button>{/if}
							<button class={rowActionCls} disabled={modelOrderSaving} onclick={() => toggleModel(m)}>{m.is_active ? t('configuration.deactivate') : t('configuration.activate')}</button>
							<button class="text-[var(--color-state-danger)] transition-opacity hover:opacity-80" disabled={modelOrderSaving} onclick={() => deleteModel(m.id)}>{t('configuration.delete')}</button>
						</div>
					</li>
				{/each}
				</ul>
				{/if}
			{/each}
		{/snippet}

		{#if loading}
			<LoadingState variant="section" label={t('configuration.loadingModels')} />
		{:else if registeredProviderTabs.length === 0}
			<EmptyState headline={t('configuration.noModelsRegistered')} class="py-4 [&_.motion-enter]:animate-none" />
		{:else}
			<Tabs id={providerTabListId} class="mb-3" value={activeProviderTab ?? ''} items={registeredProviderTabs} onchange={selectRegisteredProvider} ariaLabel={t('configuration.providerSettings')} />
			{#each registeredProviderTabs as tab (tab.value)}
				<div id={tab.panelId} role="tabpanel" aria-labelledby="{providerTabListId}-{tab.value}" hidden={tab.value !== activeProviderTab}>
					{#if tab.value === activeProviderTab}
						<div class="mb-4 flex flex-wrap gap-2" aria-label={t('pricing.registeredKindTabs')}>
							{#each providerKindChips as kind (kind)}
								<Button variant={hiddenKinds.includes(kind) ? 'outline' : 'primary'} size="sm" ariaPressed={!hiddenKinds.includes(kind)} disabled={deletingBulk || modelOrderSaving} onclick={() => toggleModelKind(kind)}>{modelKindLabel(kind)} · {formatNumber(providerKindCounts.get(kind) ?? 0)}</Button>
							{/each}
						</div>
						<div class="mb-3">
							<p id="model-reorder-help" class="mt-1 text-xs text-[var(--color-ink-2)]">{t('pricing.modelReorderHelp')}</p>
							<p role="status" aria-live="polite" class="mt-1 text-xs text-[var(--color-ink-2)]">{modelOrderStatus}</p>
							{#if modelOrderSaveError}<Alert tone="danger" class="mt-2">{modelOrderSaveError}</Alert>{/if}
						</div>
						<div class="mb-2 flex items-center justify-between gap-3 px-1">
							<label class="flex cursor-pointer items-center gap-2 text-xs text-[var(--color-ink-2)]">
								<input type="checkbox" checked={allModelsSelected} disabled={deletingBulk || modelOrderSaving} onchange={(e) => toggleAllModels(e.currentTarget.checked)} />
								{t('configuration.selectAllWithCount', { v0: selectedCount > 0 ? ` (${formatNumber(selectedCount)})` : '' })}
							</label>
							{#if selectedCount > 0}
								<Button variant="danger-outline" size="sm" onclick={deleteSelectedModels} disabled={deletingBulk || modelOrderSaving} ariaBusy={deletingBulk}>
									{#if deletingBulk}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{deletingBulk ? t('configuration.deleting') : t('configuration.deleteSelected', { v0: formatNumber(selectedCount) })}
								</Button>
							{/if}
						</div>
						{#each providerKindChips.filter((kind) => !hiddenKinds.includes(kind)) as kind (kind)}
							{@render activeModelsPanel(kind)}
						{/each}
						{#if visibleModels.length === 0}<EmptyState headline={t('pricing.filteredEmpty')} class="py-4 [&_.motion-enter]:animate-none" />{/if}
					{/if}
				</div>
			{/each}
		{/if}
	</section>
	{/if}

	{#if section === 'models'}
	{#if creationOpen}
	<Modal open={creationOpen} onClose={closeCreation} dismissible={!creationBusy} ariaLabel={t('configuration.addModel')}>
		<Card surface="modal" padding="none" class="flex max-h-[calc(100dvh-2rem)] w-[min(48rem,calc(100vw-2rem))] max-w-full flex-col">
			<header class="shrink-0 border-b border-line p-5">
				<h3 class="text-base font-semibold text-ink-1">{registrationReview ? t('configuration.reviewModelRegistration') : t('configuration.addModel')}</h3>
			</header>
			<div class="min-h-0 flex-1 overflow-y-auto p-5" data-testid="model-creation-body">
				<Field label={t('configuration.discoveryProvider')} for="model-creation-provider">
					<SelectInput id="model-creation-provider" value={String(mProviderId)} onchange={(event) => { const value = (event.currentTarget as HTMLSelectElement).value; mProviderId = value ? Number(value) : ''; changeCreationProvider(); }} disabled={creationBusy}>
						<option value="">{t('configuration.selectProvider')}</option>
						{#each providers as provider (provider.id)}<option value={String(provider.id)}>{provider.name}</option>{/each}
					</SelectInput>
				</Field>
				{#if compatibleProvider(mProviderId)}<Alert tone="warning" class="mt-3">{nativeT('compatible.help')}</Alert>{/if}
				<div class="my-4 flex flex-wrap gap-2" role="group" aria-label={t('configuration.modelRegistrationMethod')}>
					<Button variant={creationMethod === 'discover' ? 'secondary' : 'ghost'} onclick={() => changeCreationMethod('discover')} disabled={creationBusy} ariaPressed={creationMethod === 'discover'}>{t('configuration.discoverModelsMethod')}</Button>
					<Button variant={creationMethod === 'manual' ? 'secondary' : 'ghost'} onclick={() => changeCreationMethod('manual')} disabled={creationBusy} ariaPressed={creationMethod === 'manual'}>{t('configuration.manualModelMethod')}</Button>
				</div>
				{#if !registrationReview && creationMethod === 'discover' && Object.keys(uncertainRegistrations).length}
					<Alert tone="warning" class="mb-3">{t('configuration.registrationOutcomeUnknown')}</Alert>
				{/if}
				{#if registrationReview}
					<div data-testid="model-registration-review">
						<p class="text-sm text-ink-2">{t('configuration.registrationReviewProviderCount', { v0: registrationReview.providerName, v1: formatNumber(registrationReview.entries.length) })}</p>
						<Alert tone="info" class="mt-3">{nativeT(compatibleProvider(registrationReview.providerId) ? 'compatible.help' : 'price.precedence')}</Alert>
						<div class="mt-4 space-y-4">
							{#each registrationReview.entries as entry, index (entry.name)}
								<div class="border-t border-line pt-4" data-testid="registration-entry">
									<p class="break-all font-mono text-sm text-ink-1">{entry.name}</p>
									<p class="mt-1 text-xs text-ink-2">{t('configuration.registrationReportedLimits', { v0: entry.purpose === 'unknown' ? t('pricing.candidateReadiness', { kind: t('pricing.unknownPurpose') }) : entry.purpose === 'non_chat' ? t('pricing.candidateReadiness', { kind: t('pricing.nonChatPurpose') }) : t('configuration.reviewChatCandidate'), v1: entry.inputTokenLimit == null ? t('configuration.unknown') : formatNumber(entry.inputTokenLimit), v2: entry.outputTokenLimit == null ? t('configuration.unknown') : formatNumber(entry.outputTokenLimit) })}</p>
									{#if registrationOutcomes[entry.name] === 'success'}
										<Pill tone="success" size="sm">{t('configuration.registeredNoRepeatRequest')}</Pill>
										{#if activationHeld[entry.name]}
											<Alert tone="warning" class="mt-2">
												{t('pricing.imageSavedInactive')} {activationHeld[entry.name].message}
												{#if activationHeld[entry.name].unsupported.length}
													{t('pricing.imageUnsupportedVariantList', { variants: activationHeld[entry.name].unsupported.join(', ') })}
												{/if}
											</Alert>
										{/if}
									{:else if registrationOutcomes[entry.name] === 'unknown'}
										<Alert tone="warning">{t('configuration.registrationOutcomeUnknown')}</Alert>
									{:else}
										{#if registrationOutcomes[entry.name] === 'pending'}<LoadingState variant="inline" label={t('configuration.registering')} />{/if}
										{#if registrationOutcomes[entry.name] === 'failed'}<Pill tone="warning" size="sm">{t('configuration.registrationFailedRetryThisModelOnly')}</Pill>{/if}
										<div class="mt-3 grid gap-3 sm:grid-cols-2">
											<Field label={t('configuration.modelNameEGGpt4o')} for="review-name-{index}"><TextInput id="review-name-{index}" bind:value={entry.modelName} disabled={registeringBulk} /></Field>
											<Field label={t('configuration.reviewDisplayName', { v0: entry.name })} for="review-display-{index}"><TextInput id="review-display-{index}" placeholder={t('configuration.optional')} bind:value={entry.displayName} disabled={registeringBulk} /></Field>
											<Field label={t('pricing.reviewKind', { name: entry.name })} for="review-kind-{index}" error={reviewPriceError(entry)}>
												<SelectInput id="review-kind-{index}" bind:value={entry.kind} disabled={registeringBulk}><option value="">{t('pricing.selectKind')}</option>{#each Object.entries(MEDIA_LABELS) as [kind, label]}<option value={kind}>{label}</option>{/each}</SelectInput>
											</Field>
										</div>
										{#if entry.kind}
										<ModelMediaPricingEditor kind={entry.kind} bind:draft={entry.mediaPricing} bind:imageDraft={entry.imagePricing}
											useImageCatalog={matchingReviewCatalog(entry)} providerType={providerType(registrationReview.providerId)}
											hasImageAudio={entry.catalogEntry?.input_modalities?.includes('audio') || entry.catalogEntry?.output_modalities?.includes('audio')}
											prefix="review-media-{index}" disabled={registeringBulk}>
											{#snippet textPricing()}
												<div class="grid gap-3 sm:grid-cols-2">
													<Field label={t('configuration.reviewInputPrice', { v0: entry.name })} for="review-input-{index}" help={t('configuration.usd1mTokens')} error={reviewPriceError(entry)}><TextInput id="review-input-{index}" inputmode="decimal" placeholder={t('configuration.eG2')} bind:value={entry.inputPrice} disabled={registeringBulk} ariaInvalid={Boolean(reviewPriceError(entry))} /></Field>
													{#if inputTokenOnly(entry.kind)}
														<p class="text-sm text-ink-2">{t(entry.kind === 'decision' ? 'pricing.decisionInputOnly' : 'pricing.embeddingInputOnly')}</p>
													{:else}
														<Field label={t('configuration.reviewOutputPrice', { v0: entry.name })} for="review-output-{index}" help={t('configuration.usd1mTokens')} error={reviewPriceError(entry)}><TextInput id="review-output-{index}" inputmode="decimal" placeholder={t('configuration.eG8')} bind:value={entry.outputPrice} disabled={registeringBulk} ariaInvalid={Boolean(reviewPriceError(entry))} /></Field>
													{/if}
												</div>
										{#if cachePricingAvailable && !inputTokenOnly(entry.kind)}
											<div class="mt-3 grid gap-3 sm:grid-cols-3">
												{#each CACHE_PRICE_FIELDS as field (field.key)}<Field label={field.label} for="review-cache-{index}-{field.slug}" help={t('configuration.usd1mTokens')} error={cachePriceError(entry.cachePrices[field.key])}><TextInput id="review-cache-{index}-{field.slug}" bind:value={entry.cachePrices[field.key]} inputmode="decimal" disabled={registeringBulk} /></Field>{/each}
											</div>
										{/if}
											{/snippet}
										</ModelMediaPricingEditor>
										{/if}
									{/if}
								</div>
							{/each}
						</div>
					</div>
				{:else if creationMethod === 'discover'}
		<div>
					<Button
						variant="secondary"
						onclick={() => {
							if (!mProviderId) return toast.error(t('configuration.selectAProvider'));
							void discover(mProviderId);
						}}
						disabled={!mProviderId || discovering || creationBusy}
						ariaBusy={discovering}
					>
						{#if discovering}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{discovering ? t('configuration.fetching') : t('configuration.loadModels')}
					</Button>
			<p class="mt-2 text-xs text-[var(--color-ink-2)]">{nativeT(compatibleProvider(mProviderId) ? 'compatible.help' : 'catalog.description')}</p>
			{#if discoverId === mProviderId && discoverId !== null}
				<div class="mt-4 border-t border-[var(--color-line)] pt-4" data-testid="model-discovery">
					<div class="mb-3 flex flex-wrap items-center justify-between gap-2">
						<p class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.discoveredCandidates', { v0: providerName(discoverId) })}</p>
						<div class="flex gap-2">
							<Button variant="secondary" size="sm" onclick={retryDiscovery} disabled={discovering || registeringBulk} ariaBusy={discovering}>{#if discovering}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{discovering ? t('configuration.fetching') : t('configuration.fetchAgain')}</Button>
							<Button variant="ghost" size="sm" onclick={resetDiscovery}>{t('configuration.closeDiscovery')}</Button>
						</div>
					</div>
					{#if discovering}
						<LoadingState variant="section" label={t('configuration.loadingModelList')} class="text-sm text-ink-2" />
					{:else if discoveryError}
						<Alert tone="warning">{discoveryError}</Alert>
					{:else if discovery}
						<p class="mb-3 text-xs text-[var(--color-ink-2)]" data-testid="discovery-provenance">
							{t('configuration.discoveryProvenance', { v0: discovery.source === 'api' ? t('configuration.providerApi') : discovery.source === 'catalog' ? t('configuration.staticCatalog') : t('configuration.noListProvided'), v1: discovery.live_status === 'success' ? t('configuration.responseReceived') : discovery.live_status === 'empty' ? t('configuration.successfulEmptyResult') : discovery.live_status === 'unsupported' ? t('configuration.unsupported') : discovery.live_status === 'error' ? t('configuration.failed') : t('configuration.statusUnknown'), v2: discovery.complete === true ? t('configuration.complete') : discovery.complete === false ? t('configuration.incomplete') : t('configuration.unknown') })}
							{#if discovery.fetched_at} {t('configuration.discoveryFetchedAt', { v0: new Date(discovery.fetched_at).toLocaleString(intlLocale()) })}{/if}
							{t('configuration.discoveryModelCounts', { v0: formatNumber(discovery.models.length), v1: formatNumber(filteredAvailable.length) })}
						</p>
						{#if discovery.error}
							<Alert tone="warning" class="mb-3">{discovery.error.message} {discovery.error.retryable ? t('configuration.youCanFetchAgain') : t('configuration.checkTheConnectionSettings')}</Alert>
						{/if}
						{#if discovery.live_status === 'error' && !discovery.error}
							<Alert tone="warning" class="mb-3">{t('configuration.liveModelLookupFailedCheckTheConnectionAndFetch')}</Alert>
						{/if}
						{#if discovery.live_status === 'empty' && discovery.models.length === 0}
							<Alert tone="info">{t('configuration.theLookupSucceededButReturnedNoModelsAddThem')}</Alert>
						{:else if discovery.live_status === 'unsupported' && discovery.models.length === 0}
							<Alert tone="info">{t('configuration.thisProviderDoesNotSupportModelLookupYouCan')}</Alert>
						{:else if discovery.models.length === 0 && !discovery.error && discovery.live_status !== 'error'}
							<Alert tone="info">{t('configuration.noCandidatesProvidedCheckTheLookupStatusOrAdd')}</Alert>
						{/if}
						{#if discovery.models.length > 0 && discovery.live_status !== 'error'}
							<Alert tone="info" class="mb-3">{nativeT(compatibleProvider(mProviderId) ? 'compatible.help' : 'price.precedence')}</Alert>
							{#if isSubscriptionProviderId(mProviderId)}
								<Alert tone="info" class="mb-3">{t('configuration.theseAreSubscriptionCatalogCandidatesAvailabilityUnderYourCurrent')}</Alert>
							{/if}
							<div class="mb-3 flex flex-wrap gap-3 text-xs">
								<Button variant="ghost" size="xs" onclick={() => toggleAllFiltered(true)}>{t('configuration.selectAll')}</Button>
								<Button variant="ghost" size="xs" onclick={() => toggleAllFiltered(false)}>{t('configuration.clearSelection')}</Button>
							</div>
							<div class="mb-3">
								<Field label={t('configuration.filterCandidateModels')} for="discovery-candidate-filter" help={commonT('table.regexHelp')} error={compiledAvailFilter.error ? commonT('table.regexError') : undefined}>
									<TextInput id="discovery-candidate-filter" type="search" placeholder={t('configuration.searchModelIdOrDisplayName')} bind:value={availFilter} oninput={() => (selectedAvail = {})} disabled={registeringBulk} ariaInvalid={compiledAvailFilter.error} />
								</Field>
							</div>
							<fieldset disabled={registeringBulk}>
								<TableViewControls view={availableView} class="" />
							</fieldset>
							<div class="space-y-1 rounded-lg border border-line p-2">
								{#each filteredAvailable as candidate (candidate.id)}
									<label class="flex items-start gap-2 rounded-md px-2 py-2 text-sm text-[var(--color-ink-1)] hover:bg-[var(--color-surface-selected)]">
										<input class="mt-1" type="checkbox" aria-label={candidate.id} disabled={registeringBulk} bind:checked={selectedAvail[candidate.id]} />
										<span class="min-w-0 break-all"><span class="block font-mono">{candidate.id}</span>
											{#if candidate.display_name}<span class="block text-xs text-[var(--color-ink-2)]">{candidate.display_name}</span>{/if}
											<span class="block text-xs text-[var(--color-ink-2)]">{t('pricing.candidateReadiness', { kind: knownModelKind(candidate.model_kind) ? MEDIA_LABELS[knownModelKind(candidate.model_kind)!] : candidate.model_kind == null && candidate.purpose === 'chat' ? t('pricing.textCandidate') : t('pricing.unknownKind') })}</span>
										</span>
									</label>
								{:else}
									<EmptyState headline={t('configuration.noUnregisteredModelsMatchTheFilters')} class="py-4 [&_.motion-enter]:animate-none" />
								{/each}
							</div>
						{/if}
					{/if}
				</div>
			{/if}
		</div>
				{:else}
		<div>
			<div class="grid grid-cols-1 gap-3 md:grid-cols-3">
				<select class={inputCls} aria-label={t('configuration.modelType')} bind:value={mKind} disabled={addingModel}>
					{#each Object.entries(MEDIA_LABELS) as [kind, label]}
						<option value={kind} disabled={kind === 'decision' && !decisionProviderSupported(mProviderId)}>{label}</option>
					{/each}
				</select>
				<input class={inputCls} placeholder={t('configuration.modelNameEGGpt4o')} bind:value={mName} disabled={addingModel} />
				<input class={inputCls} placeholder={t('configuration.displayNameOptional')} bind:value={mDisplay} disabled={addingModel} />
			</div>
			<ModelMediaPricingEditor kind={mKind} bind:draft={mPricing} bind:imageDraft={mImagePricing} providerType={providerType(mProviderId)} prefix="model-create" disabled={addingModel}>
				{#snippet textPricing()}
			<div class="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
				<Field label={t('configuration.input')} for="model-create-input-price" required={compatibleProvider(mProviderId)} help={t('configuration.usd1mTokens')} error={manualPricingAttempted && compatibleProvider(mProviderId) && !mInputPrice.trim() ? nativeT('compatible.requiredRates') : undefined}>
					<TextInput id="model-create-input-price" inputmode="decimal" placeholder={t('configuration.inputPriceUsd1mTokens')} bind:value={mInputPrice} required={compatibleProvider(mProviderId)} disabled={addingModel} ariaInvalid={manualPricingAttempted && compatibleProvider(mProviderId) && !mInputPrice.trim()} />
				</Field>
				{#if inputTokenOnly(mKind)}
					<p class="text-sm text-ink-2">{t(mKind === 'decision' ? 'pricing.decisionInputOnly' : 'pricing.embeddingInputOnly')}</p>
				{:else}
					<Field label={t('configuration.output')} for="model-create-output-price" required={compatibleProvider(mProviderId)} help={t('configuration.usd1mTokens')} error={manualPricingAttempted && compatibleProvider(mProviderId) && !mOutputPrice.trim() ? nativeT('compatible.requiredRates') : undefined}>
						<TextInput id="model-create-output-price" inputmode="decimal" placeholder={t('configuration.outputPriceUsd1mTokens')} bind:value={mOutputPrice} required={compatibleProvider(mProviderId)} disabled={addingModel} ariaInvalid={manualPricingAttempted && compatibleProvider(mProviderId) && !mOutputPrice.trim()} />
					</Field>
				{/if}
			</div>
			{#if cachePricingAvailable && !inputTokenOnly(mKind)}
			<div class="mt-4 border-t border-[var(--color-line)] pt-4" role="group" aria-labelledby="model-create-cache-heading" data-testid="model-create-cache-prices">
				<p id="model-create-cache-heading" class="text-xs font-semibold text-[var(--color-ink-1)]">{t('configuration.promptCacheRatesOptional')}</p>
				<p class="mt-1 text-xs leading-relaxed text-[var(--color-ink-2)]">
					{nativeT('price.cacheHelp')}
				</p>
				<div class="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
					{#each CACHE_PRICE_FIELDS as field (field.key)}
						<Field label={field.label} for="model-create-cache-{field.slug}" help={t('configuration.usd1mTokens')} error={mCacheErrors[field.key]}>
							<TextInput
								id="model-create-cache-{field.slug}"
								inputmode="decimal"
								placeholder={t('configuration.eG03')}
								bind:value={mCachePrices[field.key]}
								disabled={addingModel}
								ariaInvalid={Boolean(mCacheErrors[field.key])}
								oninput={(event) => (mCacheErrors = recheckCachePrice(mCacheErrors, field.key, (event.currentTarget as HTMLInputElement).value))}
							/>
						</Field>
					{/each}
				</div>
			</div>
			{/if}
				{/snippet}
			</ModelMediaPricingEditor>
			{#if manualProviderError}
				<Alert tone="warning" class="mt-3">{mKind === 'decision' ? manualProviderError : t('configuration.mediaModelsCanOnlyBeRegisteredWithDirectlyConnected')}</Alert>
			{/if}
			{#if manualOutcomeUnknown || registrationUncertain(mProviderId, mName)}<Alert tone="warning" class="mt-3">{t('configuration.registrationOutcomeUnknown')}</Alert>{/if}
		</div>
				{/if}
			</div>
			<footer class="flex shrink-0 flex-wrap justify-end gap-2 border-t border-line p-5">
				<Button variant="secondary" onclick={closeCreation} disabled={creationBusy}>{t('configuration.close')}</Button>
				{#if registrationReview}
					<Button variant="secondary" onclick={() => (registrationReview = null)} disabled={registeringBulk}>{t('configuration.cancel')}</Button>
					<Button onclick={() => registerSelected(false)} disabled={registeringBulk || registrationMode === 'active' || !registrationReview.entries.some((entry) => !['success', 'unknown'].includes(registrationOutcomes[entry.name])) || registrationReview.entries.some((entry) => !['success', 'unknown'].includes(registrationOutcomes[entry.name]) && Boolean(reviewPriceError(entry)))} ariaBusy={registeringBulk && registrationMode === 'inactive'}>{#if registeringBulk && registrationMode === 'inactive'}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{registeringBulk && registrationMode === 'inactive' ? t('configuration.registering') : t('configuration.saveAsInactive')}</Button>
					<Button variant="accent" onclick={() => registerSelected(true)} disabled={registeringBulk || registrationMode === 'inactive' || !registrationReview.entries.some((entry) => !['success', 'unknown'].includes(registrationOutcomes[entry.name])) || !reviewCanActivate(registrationReview)} ariaBusy={registeringBulk && registrationMode === 'active'}>{#if registeringBulk && registrationMode === 'active'}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{registeringBulk && registrationMode === 'active' ? t('configuration.registeringAndActivating') : t('configuration.confirmPricingRegisterAndActivate')}</Button>
				{:else if creationMethod === 'manual'}
					<Button onclick={addModel} disabled={addingModel || manualOutcomeUnknown || registrationUncertain(mProviderId, mName) || !mProviderId || !mName.trim() || Boolean(manualProviderError)} ariaBusy={addingModel}>{#if addingModel}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{addingModel ? t('configuration.adding') : t('configuration.addModel')}</Button>
				{:else if discovery && discovery.live_status !== 'error'}
					<Button onclick={reviewSelected} disabled={!Object.values(selectedAvail).some(Boolean)}>{t('configuration.reviewSelectedModels')}</Button>
				{/if}
			</footer>
		</Card>
	</Modal>
	{/if}

	<Modal open={editingPrice !== null} onClose={() => { if (!priceSaving) editingPrice = null; }} dismissible={!priceSaving} ariaLabel={t('configuration.editModelPricing')}>
		<div class="max-h-[calc(100vh-2rem)] w-[min(32rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-raised)] p-5 shadow-[var(--shadow-restraint)]">
			<h3 class="text-base font-semibold text-[var(--color-ink-1)]">{t('configuration.editModelPricing')}</h3>
			<p class="mt-1 text-sm text-[var(--color-ink-2)]">{modelKindLabel(editingPrice?.model_kind ?? 'text')} · {editingPrice ? displayModelTitle(editingPrice) : ''}</p>
			{#if editingPrice}
			{#if editingPrice?.provider_family === 'native' && editingPrice.catalog_entry}
				<Alert tone="info" class="mt-3">{nativeT('price.followHelp')}</Alert>
				<Button variant="outline" size="sm" class="mt-3" onclick={followPublishedPrices} disabled={priceSaving || followPriceUnknown}>{nativeT('price.follow')}</Button>
				{#if followPriceUnknown}<Alert tone="warning" class="mt-3">{t('configuration.registrationOutcomeUnknown')}</Alert>{/if}
			{/if}
			<ModelMediaPricingEditor kind={editingPrice.model_kind ?? 'text'} bind:draft={editPricing} bind:imageDraft={editImagePricing}
				useImageCatalog={editingPrice.catalog_entry?.kind === 'image'} providerType={providerType(editingPrice.provider_id)}
				hasImageAudio={editingPrice.catalog_entry?.input_modalities?.includes('audio') || editingPrice.catalog_entry?.output_modalities?.includes('audio')}
				readiness={editingPrice.image_pricing_readiness}
				prefix="model-edit" disabled={priceSaving} hasStoredTextPrices={editingPrice.input_price_per_million != null || editingPrice.output_price_per_million != null || CACHE_PRICE_FIELDS.some(({ key }) => editingPrice?.[key] != null)}>
				{#snippet textPricing()}
				<p class="mt-1 text-sm text-[var(--color-ink-2)]">{t('pricing.independentTextEditHelp')}</p>
			<div class="mt-4 grid gap-3 sm:grid-cols-2">
				<Field label={t('configuration.input')} for="model-edit-input-price">
					<TextInput id="model-edit-input-price" inputmode="decimal" placeholder={t('configuration.usd1mTokens')} bind:value={editInputPrice} disabled={priceSaving} />
				</Field>
				{#if inputTokenOnly(editingPrice?.model_kind)}
					<p class="text-sm text-[var(--color-ink-2)]">{t(editingPrice?.model_kind === 'decision' ? 'pricing.decisionInputOnly' : 'pricing.embeddingInputOnly')}</p>
				{:else}
					<Field label={t('configuration.output')} for="model-edit-output-price">
						<TextInput id="model-edit-output-price" inputmode="decimal" placeholder={t('configuration.usd1mTokens')} bind:value={editOutputPrice} disabled={priceSaving} />
					</Field>
				{/if}
			</div>
			{#if editingPrice && !inputTokenOnly(editingPrice.model_kind) && cachePricingSupported(editingPrice)}
			<div class="mt-4 border-t border-[var(--color-line)] pt-4" role="group" aria-labelledby="model-edit-cache-heading">
				<p id="model-edit-cache-heading" class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.promptCacheRatesOptional')}</p>
				<p class="mt-1 text-xs leading-relaxed text-[var(--color-ink-2)]">
					{nativeT('price.cacheHelp')}
				</p>
				<div class="mt-3 grid gap-3 sm:grid-cols-3">
					{#each CACHE_PRICE_FIELDS as field (field.key)}
						<Field label={field.label} for="model-edit-cache-{field.slug}" help={t('configuration.usd1mTokens')} error={editCacheErrors[field.key]}>
							<TextInput
								id="model-edit-cache-{field.slug}"
								inputmode="decimal"
								placeholder={t('configuration.eG03')}
								bind:value={editCachePrices[field.key]}
								disabled={priceSaving}
								ariaInvalid={Boolean(editCacheErrors[field.key])}
								oninput={(event) => (editCacheErrors = recheckCachePrice(editCacheErrors, field.key, (event.currentTarget as HTMLInputElement).value))}
							/>
						</Field>
					{/each}
				</div>
			</div>
			{/if}
				{/snippet}
			</ModelMediaPricingEditor>
			{/if}
			<div class="mt-5 flex justify-end gap-2">
				<Button variant="secondary" disabled={priceSaving} onclick={() => (editingPrice = null)}>{t('configuration.cancel')}</Button>
				<Button onclick={savePrice} disabled={priceSaving} ariaBusy={priceSaving}>{#if priceSaving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{priceSaving ? t('configuration.saving') : t('configuration.save')}</Button>
			</div>
		</div>
	</Modal>

	{#if editingKind}
		<ModelKindEditor model={editingKind} mediaSupported={mediaProviderSupported(editingKind.provider_id)} decisionSupported={decisionProviderSupported(editingKind.provider_id)} {token} {projectId} onclose={() => (editingKind = null)} onsaved={async () => { selectedModelIds = {}; resetModelDrag(); await load(); }} />
	{/if}

	<Modal open={editingCapabilities !== null} onClose={() => { if (!capSaving) editingCapabilities = null; }} dismissible={!capSaving} ariaLabel={t('configuration.editModelCapabilities')}>
		<div class="max-h-[calc(100vh-2rem)] w-[min(32rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-raised)] p-5 shadow-[var(--shadow-restraint)]">
			<h3 class="text-base font-semibold text-[var(--color-ink-1)]">{t('configuration.editModelCapabilities')}</h3>
			{#if editingCapabilities}
				<p class="mt-2 break-all font-mono text-sm text-[var(--color-ink-1)]">{editingCapabilities.model_name}</p>
				<Alert tone="warning" class="mt-3">{t('configuration.capabilitySourceGuidance', { v0: editingCapabilities.effective_capability_source ?? t('configuration.unknown') })}</Alert>
				{#if capSuggestedInputLimit !== null}
					<p class="mt-3 text-sm text-[var(--color-ink-2)]">{t('configuration.candidateContextLimitGuidance', { v0: formatNumber(capSuggestedInputLimit) })}</p>
				{/if}
				<div class="mt-4 grid gap-3 sm:grid-cols-2">
					<label class="flex items-center gap-2 text-sm text-[var(--color-ink-1)]"><input type="checkbox" bind:checked={capVision} disabled={capSaving} />{t('configuration.imageInputVision')}</label>
					<label class="flex items-center gap-2 text-sm text-[var(--color-ink-1)]"><input type="checkbox" bind:checked={capReasoning} disabled={capSaving} />{t('configuration.reasoning')}</label>
					<label class="flex items-center gap-2 text-sm text-[var(--color-ink-1)]"><input type="checkbox" bind:checked={capToolCall} disabled={capSaving} />{t('configuration.toolCalls')}</label>
					<label class="flex items-center gap-2 text-sm text-[var(--color-ink-1)]"><input type="checkbox" bind:checked={capAttachment} disabled={capSaving} />{t('configuration.fileAttachments')}</label>
					{#if providerType(editingCapabilities.provider_id) === 'openai'}
						<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={capDecisions} disabled={capSaving} />{nativeT('decisions.label')}</label>
					{/if}
				</div>
				<div class="mt-4">
					<Field label={t('configuration.contextLimit')} for="model-capability-context" help={t('configuration.totalContextTokensLeaveBlankIfUnknown')} error={contextLimitError(capContextLimit)}>
						<TextInput id="model-capability-context" inputmode="numeric" placeholder={t('configuration.eG128000')} bind:value={capContextLimit} disabled={capSaving} ariaInvalid={Boolean(contextLimitError(capContextLimit))} />
					</Field>
				</div>
				{#if capError}<Alert tone="warning" class="mt-3">{capError}</Alert>{/if}
				<div class="mt-5 flex justify-end gap-2">
					<Button variant="secondary" onclick={() => (editingCapabilities = null)} disabled={capSaving}>{t('configuration.cancel')}</Button>
					<Button onclick={saveCapabilities} disabled={capSaving || Boolean(contextLimitError(capContextLimit))} ariaBusy={capSaving}>{#if capSaving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{capSaving ? t('configuration.saving') : t('configuration.saveCapabilities')}</Button>
				</div>
			{/if}
		</div>
	</Modal>

	{/if}


	{#if section === 'tools'}
		<div class="mt-2">
			<ChatExtensionsManager base="/api/v1/chat/admin" />
		</div>
	{/if}
</div>

<style>
	.model-card { position: relative; }
	.model-card[draggable='true'] { cursor: grab; }
	.model-card[data-dragging='true'] { opacity: 0.45; }
	.model-card[data-drop-edge] { border-color: var(--color-accent); }
	.model-card[data-drop-edge]::before {
		content: '';
		position: absolute;
		left: 0;
		right: 0;
		height: 2px;
		background: var(--color-accent);
	}
	.model-card[data-drop-edge='before']::before { top: -6px; }
	.model-card[data-drop-edge='after']::before { bottom: -6px; }
</style>
