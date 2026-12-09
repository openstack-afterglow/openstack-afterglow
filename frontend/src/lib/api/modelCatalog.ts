/** Lumen's per-text-model domain-pool admission readiness (absent before Lumen 0.6.21). */
export interface DomainBillingReadiness {
	ready: boolean;
	reason_code: 'pricing_unavailable' | 'output_budget_unenforced' | 'context_limit_unknown' | null;
}

export interface ModelCatalogRow {
	id: number;
	provider_id?: number;
	provider?: string | null;
	provider_type?: string | null;
	model_name: string;
	display_name: string;
	domain_billing?: DomainBillingReadiness | null;
	recommend_rank?: number | null;
	is_default_chat?: boolean;
	fallback_group?: string | null;
}

/** Pick the admin-designated chat model, then the first ranked recommendation, when no saved choice exists. */
export function defaultChatModel<T extends ModelCatalogRow>(
	models: readonly T[],
	isReady: (model: T) => boolean = () => true
): T | null {
	const ready = models.filter(isReady);
	return ready.find((model) => model.is_default_chat)
		?? ready.filter((model) => model.recommend_rank != null)
			.toSorted((a, b) => a.recommend_rank! - b.recommend_rank! || a.id - b.id)[0]
		?? ready[0]
		?? null;
}

export interface ModelProvider<T extends ModelCatalogRow> {
	key: string;
	label: string | null;
	models: T[];
}

export function modelProviderKey(model: ModelCatalogRow): string {
	return model.provider_id == null
		? `provider:${model.provider ?? model.provider_type ?? ''}`
		: String(model.provider_id);
}

export function groupModelProviders<T extends ModelCatalogRow>(models: readonly T[]): ModelProvider<T>[] {
	const groups = new Map<string, ModelProvider<T>>();
	for (const model of models) {
		const key = modelProviderKey(model);
		const existing = groups.get(key);
		if (existing) existing.models.push(model);
		else groups.set(key, { key, label: model.provider ?? model.provider_type ?? null, models: [model] });
	}
	return [...groups.values()];
}

export function resolveCatalogModel<T extends ModelCatalogRow>(
	models: readonly T[], rowId?: number | null, legacyName?: string | null
): T | undefined {
	if (rowId != null) return models.find((model) => model.id === rowId);
	if (!legacyName) return undefined;
	let match: T | undefined;
	for (const model of models) {
		if (model.model_name !== legacyName) continue;
		if (match) return undefined;
		match = model;
	}
	return match;
}

export const LAST_CHAT_MODEL_ID = 'chat:lastModelId';
const LEGACY_CHAT_MODEL = 'chat:lastModel';

export function restoreChatModel<T extends ModelCatalogRow>(models: readonly T[], storage: Storage): T | null | undefined {
	const saved = storage.getItem(LAST_CHAT_MODEL_ID);
	if (saved !== null) return resolveCatalogModel(models, Number(saved)) ?? null;
	const name = storage.getItem(LEGACY_CHAT_MODEL);
	if (name === null) return undefined;
	const legacy = resolveCatalogModel(models, null, name);
	if (legacy) persistChatModel(storage, legacy.id);
	return legacy ?? null;
}

export function persistChatModel(storage: Storage, rowId: number): void {
	storage.setItem(LAST_CHAT_MODEL_ID, String(rowId));
	storage.removeItem(LEGACY_CHAT_MODEL);
}
