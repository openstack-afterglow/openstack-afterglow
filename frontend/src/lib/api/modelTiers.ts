import type { ModelCapabilities } from './chatContracts';

/** Administrator model tiers: ordered fallback chains whose first model is the tier's primary. */
export const MODEL_TIERS = ['exp', 'slow', 'default', 'smol'] as const;
export type ModelTier = (typeof MODEL_TIERS)[number];

/** One default model per non-chat role; `search` is a text model with web search. */
export const MODEL_ROLES = ['search', 'image', 'tts', 'stt', 'realtime', 'embedding', 'decision'] as const;
export type ModelRole = (typeof MODEL_ROLES)[number];

export interface ModelTierMembership {
	tier: ModelTier;
	position: number;
}

export interface ModelTiersConfig {
	tiers: Record<ModelTier, number[]>;
	role_defaults: Record<ModelRole, number | null>;
}

/** Accepts a Lumen response or an older/partial one, always returning every tier chain and role key. */
export function normalizeTiersConfig(raw: unknown): ModelTiersConfig {
	const source = (raw && typeof raw === 'object' ? raw : {}) as Partial<ModelTiersConfig>;
	const ids = (value: unknown): number[] => (Array.isArray(value) ? value.filter((id): id is number => Number.isSafeInteger(id)) : []);
	return {
		tiers: Object.fromEntries(MODEL_TIERS.map((tier) => [tier, ids(source.tiers?.[tier])])) as ModelTiersConfig['tiers'],
		role_defaults: Object.fromEntries(
			MODEL_ROLES.map((role) => {
				const id = source.role_defaults?.[role];
				return [role, Number.isSafeInteger(id) ? id : null];
			})
		) as ModelTiersConfig['role_defaults']
	};
}

export interface TierCandidate {
	id: number;
	model_name: string;
	display_name?: string | null;
	model_kind?: string;
	is_active?: boolean;
	capabilities?: ModelCapabilities | null;
	effective_capabilities?: ModelCapabilities | null;
	tiers?: ModelTierMembership[];
	role_defaults?: string[];
	/** The provider's published state of the model, from the native catalog. */
	catalog_entry?: { status?: string } | null;
}

/** 'deprecated' or 'retired' when the provider announced the end of the model, otherwise null. */
export function providerEndOfLife(model: TierCandidate | undefined): 'deprecated' | 'retired' | null {
	const status = model?.catalog_entry?.status;
	return status === 'deprecated' || status === 'retired' ? status : null;
}

function isActive(model: TierCandidate): boolean {
	return model.is_active !== false;
}

function kindOf(model: TierCandidate): string {
	return model.model_kind ?? 'text';
}

/** Active text models, the only members a tier chain accepts. */
export function tierCandidates<T extends TierCandidate>(models: readonly T[]): T[] {
	return models.filter((model) => isActive(model) && kindOf(model) === 'text');
}

/** Models eligible as a role default: the matching kind, and web search for the search role. */
export function roleCandidates<T extends TierCandidate>(models: readonly T[], role: ModelRole): T[] {
	if (role === 'search') {
		return tierCandidates(models).filter((model) => (model.effective_capabilities ?? model.capabilities)?.web_search === true);
	}
	return models.filter((model) => isActive(model) && kindOf(model) === role);
}

/** Moves the entry at `index` by `delta` positions, returning a new chain (unchanged when out of range). */
export function moveInChain(chain: readonly number[], index: number, delta: -1 | 1): number[] {
	const target = index + delta;
	if (index < 0 || index >= chain.length || target < 0 || target >= chain.length) return [...chain];
	const next = [...chain];
	[next[index], next[target]] = [next[target], next[index]];
	return next;
}

export function tierPosition(model: TierCandidate, tier: ModelTier): number | null {
	return model.tiers?.find((membership) => membership.tier === tier)?.position ?? null;
}

/** Members of a tier in chain order. */
export function tierMembers<T extends TierCandidate>(models: readonly T[], tier: ModelTier): T[] {
	return models
		.filter((model) => tierPosition(model, tier) !== null)
		.toSorted((a, b) => tierPosition(a, tier)! - tierPosition(b, tier)! || a.id - b.id);
}

/** The first member of a tier that can currently be used, which is what a tier-only request resolves to. */
export function tierPrimary<T extends TierCandidate>(
	models: readonly T[],
	tier: ModelTier,
	isReady: (model: T) => boolean = () => true
): T | null {
	return tierMembers(models, tier).find(isReady) ?? null;
}

/** Tiers that have at least one usable member, in display order, each with its current primary. */
export function availableTiers<T extends TierCandidate>(
	models: readonly T[],
	isReady: (model: T) => boolean = () => true
): { tier: ModelTier; primary: T }[] {
	return MODEL_TIERS.flatMap((tier) => {
		const primary = tierPrimary(models, tier, isReady);
		return primary ? [{ tier, primary }] : [];
	});
}

/** The role's default model when it is still offered and usable. */
export function roleDefault<T extends TierCandidate>(
	models: readonly T[],
	role: ModelRole,
	isReady: (model: T) => boolean = () => true
): T | null {
	return models.find((model) => model.role_defaults?.includes(role) && isReady(model)) ?? null;
}

export const LAST_CHAT_TIER = 'chat:lastTier';

export function readStoredTier(storage: Pick<Storage, 'getItem'> | null | undefined): ModelTier | null {
	try {
		const value = storage?.getItem(LAST_CHAT_TIER) ?? null;
		return (MODEL_TIERS as readonly string[]).includes(value ?? '') ? (value as ModelTier) : null;
	} catch {
		return null;
	}
}

export function persistTier(storage: Pick<Storage, 'setItem' | 'removeItem'> | null | undefined, tier: ModelTier | null): void {
	try {
		if (tier === null) storage?.removeItem(LAST_CHAT_TIER);
		else storage?.setItem(LAST_CHAT_TIER, tier);
	} catch {
		/* storage unavailable: the choice lasts this session only */
	}
}
