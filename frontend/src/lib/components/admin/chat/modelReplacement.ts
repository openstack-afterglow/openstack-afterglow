import {
	MODEL_ROLES,
	MODEL_TIERS,
	normalizeTiersConfig,
	roleCandidates,
	tierCandidates,
	type ModelRole,
	type ModelTier,
	type ModelTiersConfig,
	type TierCandidate
} from '$lib/api/modelTiers';
import type { ProviderAccount } from './providerAccounts';

/** The fields of a registry row that decide where a model is used and what may take its place. */
export interface RegistryModel extends TierCandidate {
	provider_id: number;
	is_title_model?: boolean;
	is_memory_model?: boolean;
}

/** What the server reported in one read: the tier settings and the registry, which holds the two single-model flags. */
export interface ModelSettings {
	config: ModelTiersConfig;
	models: RegistryModel[];
}

export type ReplacementChange =
	| { place: 'tier'; tier: ModelTier; index: number; outcome: 'replace' | 'drop'; before: number[]; after: number[] }
	| { place: 'role'; role: ModelRole; outcome: 'replace' | 'keep' }
	| { place: 'title' | 'memory'; outcome: 'replace' };

export type ReplacementBlocker =
	| { code: 'same_model' | 'model_missing' | 'successor_inactive' | 'successor_kind' }
	/** Lumen refuses the whole tier settings while any entry is inactive or of the wrong kind. */
	| { code: 'invalid_entry'; place: ModelTier | ModelRole; modelId: number };

export interface ReplacementPlan {
	changes: ReplacementChange[];
	blockers: ReplacementBlocker[];
	nextConfig: ModelTiersConfig;
	/** False while a role has to keep the old model. */
	canDeactivate: boolean;
}

export type ReplacementStep = 'tiers' | 'title' | 'memory' | 'deactivate';
export type StepState = 'pending' | 'running' | 'done' | 'failed' | 'unknown';

const kindOf = (model: TierCandidate): string => model.model_kind ?? 'text';
const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

export function cloneConfig(config: ModelTiersConfig): ModelTiersConfig {
	return normalizeTiersConfig(JSON.parse(JSON.stringify(config)));
}

/** Puts `next` at `index` and keeps the position; a repeated model leaves the chain unchanged. */
export function replaceInChain(chain: readonly number[], index: number, next: number): number[] {
	if (index < 0 || index >= chain.length || chain.includes(next)) return [...chain];
	return chain.map((id, position) => (position === index ? next : id));
}

/** Active models of the same kind, except the model itself and models of a switched-off provider. */
export function successorCandidates<T extends RegistryModel>(models: readonly T[], old: RegistryModel, inactiveProviders: ReadonlySet<number> = new Set()): T[] {
	return models.filter((model) =>
		model.id !== old.id && model.is_active !== false && kindOf(model) === kindOf(old) && !inactiveProviders.has(model.provider_id));
}

/** Entries that make Lumen refuse the tier settings. Unknown models count: they were deleted meanwhile. */
export function invalidEntries(config: ModelTiersConfig, models: readonly TierCandidate[]): { place: ModelTier | ModelRole; modelId: number }[] {
	const text = new Set(tierCandidates(models).map((model) => model.id));
	return [
		...MODEL_TIERS.flatMap((tier) => config.tiers[tier].filter((id) => !text.has(id)).map((modelId) => ({ place: tier, modelId }))),
		...MODEL_ROLES.flatMap((role) => {
			const modelId = config.role_defaults[role];
			return modelId === null || roleCandidates(models, role).some((model) => model.id === modelId) ? [] : [{ place: role, modelId }];
		})
	];
}

/** Everything that changes when `newId` takes over from `oldId`. Pure: it sends nothing. */
export function planReplacement({ config, models }: ModelSettings, oldId: number, newId: number | null): ReplacementPlan {
	const nextConfig = cloneConfig(config);
	const changes: ReplacementChange[] = [];
	const blockers: ReplacementBlocker[] = [];
	const old = models.find((model) => model.id === oldId);
	const successor = newId === null ? undefined : models.find((model) => model.id === newId);

	for (const tier of MODEL_TIERS) {
		const before = config.tiers[tier];
		const index = before.indexOf(oldId);
		if (index < 0) continue;
		const drop = newId !== null && before.includes(newId);
		const after = newId === null ? [...before] : drop ? before.filter((id) => id !== oldId) : replaceInChain(before, index, newId);
		nextConfig.tiers[tier] = after;
		changes.push({ place: 'tier', tier, index, outcome: drop ? 'drop' : 'replace', before: [...before], after: [...after] });
	}
	for (const role of MODEL_ROLES) {
		if (config.role_defaults[role] !== oldId) continue;
		// Only web search can differ between two models of one kind.
		const fits = !successor || roleCandidates([successor], role).length > 0;
		if (newId !== null && fits) nextConfig.role_defaults[role] = newId;
		changes.push({ place: 'role', role, outcome: fits ? 'replace' : 'keep' });
	}
	if (old?.is_title_model) changes.push({ place: 'title', outcome: 'replace' });
	if (old?.is_memory_model) changes.push({ place: 'memory', outcome: 'replace' });

	if (!old || (newId !== null && !successor)) blockers.push({ code: 'model_missing' });
	if (newId === oldId) blockers.push({ code: 'same_model' });
	if (successor && successor.is_active === false) blockers.push({ code: 'successor_inactive' });
	if (old && successor && kindOf(old) !== kindOf(successor)) blockers.push({ code: 'successor_kind' });
	if (!blockers.length && newId !== null && !same(nextConfig, normalizeTiersConfig(config))) {
		blockers.push(...invalidEntries(nextConfig, models).map((entry) => ({ code: 'invalid_entry' as const, ...entry })));
	}
	return { changes, blockers, nextConfig, canDeactivate: !changes.some((change) => change.outcome === 'keep') };
}

/** Provider accounts and keys whose model limit names the old model. They are reported, never changed. */
export interface AccountLimit {
	account: string;
	key: string | null;
	allowsSuccessor: boolean;
}

export function accountLimits(accounts: readonly ProviderAccount[], oldId: number, newId: number | null): AccountLimit[] {
	const names = (entry: { allowed_model_ids: number[] | null }): boolean => entry.allowed_model_ids?.includes(oldId) ?? false;
	const allows = (entry: { allowed_model_ids: number[] | null }): boolean => newId !== null && (entry.allowed_model_ids?.includes(newId) ?? true);
	return accounts.flatMap((account) => [
		...(names(account) ? [{ account: account.name, key: null, allowsSuccessor: allows(account) }] : []),
		...account.credentials.filter(names).map((key) => ({ account: account.name, key: key.name, allowsSuccessor: allows(key) }))
	]);
}

/** False when model limits leave no active key for the model; true when unlimited or unknown (no accounts). */
export function limitsAllowModel(accounts: readonly ProviderAccount[], modelId: number): boolean {
	if (!accounts.some((account) => account.credentials.length)) return true;
	const open = (entry: { is_active: boolean; allowed_model_ids: number[] | null }): boolean =>
		entry.is_active && (entry.allowed_model_ids === null || entry.allowed_model_ids.includes(modelId));
	return accounts.some((account) => open(account) && account.credentials.some(open));
}

export interface ReplacementIo {
	read: () => Promise<ModelSettings>;
	saveTiers: (config: ModelTiersConfig) => Promise<unknown>;
	saveTitleModel: (id: number) => Promise<unknown>;
	saveMemoryModel: (id: number) => Promise<unknown>;
	deactivate: (id: number) => Promise<unknown>;
}

export interface ReplacementRequest {
	/** The read that the administrator confirmed. */
	confirmed: ModelSettings;
	oldId: number;
	newId: number;
	deactivate: boolean;
}

export type ReplacementResult =
	| { status: 'done' }
	/** The settings differ from the confirmed preview: nothing more was sent. `settings` is the current state. */
	| { status: 'changed'; settings: ModelSettings }
	| { status: 'stopped'; step: ReplacementStep | 'read'; error: unknown };

export function replacementSteps({ confirmed, oldId, newId, deactivate }: ReplacementRequest): ReplacementStep[] {
	const plan = planReplacement(confirmed, oldId, newId);
	return [
		...(plan.changes.some((change) => (change.place === 'tier' || change.place === 'role') && change.outcome !== 'keep') ? ['tiers' as const] : []),
		...(plan.changes.some((change) => change.place === 'title') ? ['title' as const] : []),
		...(plan.changes.some((change) => change.place === 'memory') ? ['memory' as const] : []),
		...(deactivate && plan.canDeactivate ? ['deactivate' as const] : [])
	];
}

/** A 4xx answer proves that nothing was written; anything else leaves the result open. */
export function outcomeOfError(error: unknown): 'failed' | 'unknown' {
	const status = error && typeof error === 'object' ? (error as { status?: unknown }).status : undefined;
	return typeof status === 'number' && status >= 400 && status < 500 && status !== 408 ? 'failed' : 'unknown';
}

/**
 * Applies a confirmed replacement. Every step sets a fixed target and the old model stays active until the last
 * step, so any interruption leaves each place with an active model. Calling it again with the same request reads
 * the state first, marks what is already there as done and sends only the rest.
 */
export async function runReplacement(io: ReplacementIo, request: ReplacementRequest, onStep: (step: ReplacementStep, state: StepState) => void): Promise<ReplacementResult> {
	const { confirmed, oldId, newId } = request;
	const steps = replacementSteps(request);
	const before = normalizeTiersConfig(confirmed.config);
	const target = planReplacement(confirmed, oldId, newId).nextConfig;

	let settings: ModelSettings;
	try {
		settings = await io.read();
	} catch (error) {
		return { status: 'stopped', step: 'read', error };
	}
	const now = normalizeTiersConfig(settings.config);
	const old = settings.models.find((model) => model.id === oldId);
	const successor = settings.models.find((model) => model.id === newId);
	const done = new Set<ReplacementStep>();
	const flagHolder = (flag: 'is_title_model' | 'is_memory_model', source: ModelSettings): number | null => source.models.find((model) => model[flag])?.id ?? null;

	let unchanged = Boolean(old && successor && successor.is_active !== false && kindOf(old) === kindOf(successor));
	if (steps.includes('tiers') && same(now, target)) done.add('tiers');
	else if (!same(now, before)) unchanged = false;
	for (const [step, flag] of [['title', 'is_title_model'], ['memory', 'is_memory_model']] as const) {
		const holder = flagHolder(flag, settings);
		if (steps.includes(step) && holder === newId) done.add(step);
		else if ((holder === oldId) !== (flagHolder(flag, confirmed) === oldId)) unchanged = false;
	}
	if (steps.includes('tiers') && !done.has('tiers') && planReplacement(settings, oldId, newId).blockers.length) unchanged = false;
	if (!unchanged) return { status: 'changed', settings };
	for (const step of done) onStep(step, 'done');

	for (const step of steps) {
		if (done.has(step)) continue;
		onStep(step, 'running');
		try {
			if (step === 'tiers') await io.saveTiers(target);
			else if (step === 'title') await io.saveTitleModel(newId);
			else if (step === 'memory') await io.saveMemoryModel(newId);
			else {
				// Someone may have used the old model again meanwhile; never switch off a model in use.
				let latest: ModelSettings;
				try {
					latest = await io.read();
				} catch (error) {
					onStep(step, 'failed');
					return { status: 'stopped', step, error };
				}
				if (planReplacement(latest, oldId, null).changes.length) {
					onStep(step, 'pending');
					return { status: 'changed', settings: latest };
				}
				if (latest.models.find((model) => model.id === oldId)?.is_active !== false) await io.deactivate(oldId);
			}
			onStep(step, 'done');
		} catch (error) {
			onStep(step, outcomeOfError(error));
			return { status: 'stopped', step, error };
		}
	}
	return { status: 'done' };
}
