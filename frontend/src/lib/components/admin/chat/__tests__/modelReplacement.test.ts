import { describe, expect, it, vi } from 'vitest';
import { normalizeTiersConfig, type ModelTiersConfig } from '$lib/api/modelTiers';
import {
	accountLimits, invalidEntries, limitsAllowModel, outcomeOfError, planReplacement, replaceInChain, runReplacement, successorCandidates,
	type ModelSettings, type RegistryModel, type ReplacementIo, type ReplacementStep, type StepState
} from '../modelReplacement';
import type { ProviderAccount } from '../providerAccounts';

const model = (id: number, over: Partial<RegistryModel> = {}): RegistryModel => ({ id, provider_id: 1, model_name: `m${id}`, model_kind: 'text', is_active: true, ...over });
const config = (over: { tiers?: Partial<ModelTiersConfig['tiers']>; role_defaults?: Partial<ModelTiersConfig['role_defaults']> } = {}) => normalizeTiersConfig(over);
const web = { capabilities: { web_search: true } as RegistryModel['capabilities'] };

/** A Lumen double with its real rules: tiers are one transaction and refuse inactive or non-text entries. */
function server(settings: ModelSettings) {
	const state: ModelSettings = structuredClone(settings);
	const log: string[] = [];
	const fail = new Map<string, unknown>();
	const loseAnswer = new Set<string>();
	const write = (name: string, apply: () => void) => async () => {
		log.push(name);
		if (fail.has(name)) { const error = fail.get(name); fail.delete(name); throw error; }
		apply();
		if (loseAnswer.delete(name)) throw new TypeError('network');
	};
	const flag = (key: 'is_title_model' | 'is_memory_model', id: number) => { state.models = state.models.map((row) => ({ ...row, [key]: row.id === id })); };
	const io: ReplacementIo = {
		read: async () => structuredClone(state),
		saveTiers: (next) => write('tiers', () => {
			if (invalidEntries(next, state.models).length) throw Object.assign(new Error('refused'), { status: 400 });
			state.config = structuredClone(next);
		})(),
		saveTitleModel: (id) => write('title', () => flag('is_title_model', id))(),
		saveMemoryModel: (id) => write('memory', () => flag('is_memory_model', id))(),
		deactivate: (id) => write('deactivate', () => { state.models = state.models.map((row) => (row.id === id ? { ...row, is_active: false } : row)); })()
	};
	return { state, log, fail, loseAnswer, io };
}
/** What must hold after any interruption: every place names an active model. */
function working(state: ModelSettings) {
	const active = (id: number) => state.models.find((row) => row.id === id)?.is_active !== false;
	return invalidEntries(state.config, state.models).length === 0
		&& state.models.filter((row) => row.is_title_model || row.is_memory_model).every((row) => active(row.id));
}
async function run(target: ReturnType<typeof server>, confirmed: ModelSettings, deactivate = false) {
	const states: Partial<Record<ReplacementStep, StepState>> = {};
	const result = await runReplacement(target.io, { confirmed, oldId: 1, newId: 2, deactivate }, (step, state) => { states[step] = state; });
	return { result, states };
}
const everywhere = (): ModelSettings => ({
	config: config({ tiers: { exp: [3, 1], slow: [1, 2], default: [1] }, role_defaults: { search: 1 } }),
	models: [model(1, { ...web, is_title_model: true, is_memory_model: true }), model(2, web), model(3)]
});

describe('replaceInChain', () => {
	it('keeps the position and refuses a model that is already in the chain', () => {
		expect(replaceInChain([1, 2, 3], 1, 9)).toEqual([1, 9, 3]);
		expect(replaceInChain([1, 2, 3], 1, 3)).toEqual([1, 2, 3]);
		expect(replaceInChain([1], 4, 9)).toEqual([1]);
	});
});

describe('planReplacement', () => {
	it('lists every place and drops the old entry where the successor already is', () => {
		const plan = planReplacement(everywhere(), 1, 2);
		expect(plan.blockers).toEqual([]);
		expect(plan.changes.map((change) => [change.place, change.outcome])).toEqual([
			['tier', 'replace'], ['tier', 'drop'], ['tier', 'replace'], ['role', 'replace'], ['title', 'replace'], ['memory', 'replace']
		]);
		expect(plan.nextConfig.tiers).toEqual({ exp: [3, 2], slow: [2], default: [2], smol: [] });
		expect(plan.nextConfig.role_defaults.search).toBe(2);
	});
	it('shows the uses before a successor is chosen', () => {
		const plan = planReplacement(everywhere(), 1, null);
		expect(plan.changes).toHaveLength(6);
		expect(plan.nextConfig).toEqual(everywhere().config);
	});
	it('refuses an inactive successor, another kind, the same model and an unknown model', () => {
		const models = [model(1), model(2, { is_active: false }), model(3, { model_kind: 'image' })];
		const codes = (id: number) => planReplacement({ config: config({ tiers: { default: [1] } }), models }, 1, id).blockers.map((item) => item.code);
		expect(codes(2)).toEqual(['successor_inactive']);
		expect(codes(3)).toEqual(['successor_kind']);
		expect(codes(1)).toEqual(['same_model']);
		expect(codes(99)).toEqual(['model_missing']);
	});
	it('keeps the search default when the successor cannot search and then forbids deactivation', () => {
		const settings = { config: config({ tiers: { default: [1] }, role_defaults: { search: 1 } }), models: [model(1, web), model(2)] };
		const plan = planReplacement(settings, 1, 2);
		expect(plan.nextConfig.role_defaults.search).toBe(1);
		expect(plan.canDeactivate).toBe(false);
		expect(plan.blockers).toEqual([]);
	});
	it('reports other entries that make Lumen refuse the settings', () => {
		const settings = { config: config({ tiers: { default: [1], smol: [4, 8] } }), models: [model(1), model(2), model(4, { is_active: false })] };
		expect(planReplacement(settings, 1, 2).blockers).toEqual([
			{ code: 'invalid_entry', place: 'smol', modelId: 4 }, { code: 'invalid_entry', place: 'smol', modelId: 8 }
		]);
	});
	it('offers only active models of the same kind from active providers', () => {
		const models = [model(1), model(2), model(3, { is_active: false }), model(4, { model_kind: 'image' }), model(5, { provider_id: 9 })];
		expect(successorCandidates(models, models[0], new Set([9])).map((row) => row.id)).toEqual([2]);
	});
});

describe('runReplacement', () => {
	it('changes the tiers first, the old model last, and never deletes it', async () => {
		const target = server(everywhere());
		const { result, states } = await run(target, everywhere(), true);
		expect(result).toEqual({ status: 'done' });
		expect(target.log).toEqual(['tiers', 'title', 'memory', 'deactivate']);
		expect(states).toEqual({ tiers: 'done', title: 'done', memory: 'done', deactivate: 'done' });
		expect(target.state.models.map((row) => [row.id, row.is_active])).toEqual([[1, false], [2, true], [3, true]]);
		expect(working(target.state)).toBe(true);
	});
	it('leaves the old model active unless asked', async () => {
		const target = server(everywhere());
		await run(target, everywhere());
		expect(target.log).toEqual(['tiers', 'title', 'memory']);
		expect(target.state.models[0].is_active).toBe(true);
	});
	it.each(['tiers', 'title', 'memory', 'deactivate'] as const)('leaves a working configuration when %s fails and continues with the rest', async (step) => {
		const target = server(everywhere());
		target.fail.set(step, Object.assign(new Error('refused'), { status: 503 }));
		const first = await run(target, everywhere(), true);
		expect(first.result).toMatchObject({ status: 'stopped', step });
		expect(first.states[step]).toBe('unknown');
		expect(working(target.state)).toBe(true);
		target.log.length = 0;
		const second = await run(target, everywhere(), true);
		expect(second.result).toEqual({ status: 'done' });
		expect(target.log[0]).toBe(step);
		expect(second.states).toEqual({ tiers: 'done', title: 'done', memory: 'done', deactivate: 'done' });
	});
	it('does not repeat a step whose answer was lost', async () => {
		const target = server(everywhere());
		target.loseAnswer.add('tiers');
		expect((await run(target, everywhere())).states.tiers).toBe('unknown');
		target.log.length = 0;
		expect((await run(target, everywhere())).result).toEqual({ status: 'done' });
		expect(target.log).toEqual(['title', 'memory']);
	});
	it('sends nothing when the settings differ from the confirmed preview', async () => {
		const target = server(everywhere());
		target.state.config.tiers.smol = [3];
		expect((await run(target, everywhere())).result).toMatchObject({ status: 'changed' });
		target.state.config = everywhere().config;
		target.state.models[1].is_active = false;
		expect((await run(target, everywhere())).result).toMatchObject({ status: 'changed' });
		expect(target.log).toEqual([]);
	});
	it('does not deactivate a model that is in use again', async () => {
		const target = server(everywhere());
		const save = target.io.saveMemoryModel;
		target.io.saveMemoryModel = async (id) => { await save(id); target.state.config.tiers.smol = [1]; };
		expect((await run(target, everywhere(), true)).result).toMatchObject({ status: 'changed' });
		expect(target.log).not.toContain('deactivate');
		expect(working(target.state)).toBe(true);
	});
	it('sends nothing when the first read fails', async () => {
		const target = server(everywhere());
		target.io.read = vi.fn().mockRejectedValue(new Error('offline'));
		expect((await run(target, everywhere())).result).toMatchObject({ status: 'stopped', step: 'read' });
		expect(target.log).toEqual([]);
	});
});

describe('outcomeOfError', () => {
	it('separates a refusal from an open result', () => {
		expect(outcomeOfError({ status: 400 })).toBe('failed');
		expect(outcomeOfError({ status: 503 })).toBe('unknown');
		expect(outcomeOfError(new TypeError('network'))).toBe('unknown');
	});
});

describe('provider account limits', () => {
	const key = (over: object) => ({ name: 'Key', is_active: true, allowed_model_ids: null, ...over });
	const account = (keys: object[], over: object = {}) => ({ name: 'Team', is_active: true, allowed_model_ids: null, credentials: keys, ...over }) as unknown as ProviderAccount;
	it('names the limits that hold the old model and whether they allow the successor', () => {
		const accounts = [account([key({ allowed_model_ids: [1] }), key({ name: 'Open' })], { allowed_model_ids: [1, 2] })];
		expect(accountLimits(accounts, 1, 2)).toEqual([
			{ account: 'Team', key: null, allowsSuccessor: true }, { account: 'Team', key: 'Key', allowsSuccessor: false }
		]);
	});
	it('refuses a successor that no active key may use', () => {
		expect(limitsAllowModel([account([key({ allowed_model_ids: [1] }), key({ is_active: false })])], 2)).toBe(false);
		expect(limitsAllowModel([account([key({ allowed_model_ids: [1] }), key({})])], 2)).toBe(true);
		expect(limitsAllowModel([], 2)).toBe(true);
	});
});
