import { describe, expect, it } from 'vitest';
import {
	availableTiers,
	moveInChain,
	normalizeTiersConfig,
	persistTier,
	readStoredTier,
	roleCandidates,
	roleDefault,
	tierCandidates,
	tierMembers,
	tierPrimary,
	type TierCandidate
} from '../modelTiers';

const model = (id: number, extra: Partial<TierCandidate> = {}): TierCandidate => ({ id, model_name: `m${id}`, ...extra });

describe('tier chains', () => {
	const models = [
		model(1, { tiers: [{ tier: 'default', position: 2 }, { tier: 'exp', position: 1 }] }),
		model(2, { tiers: [{ tier: 'default', position: 1 }] }),
		model(3, { tiers: [{ tier: 'smol', position: 1 }] }),
		model(4)
	];

	it('orders members by chain position and skips models that cannot be used', () => {
		expect(tierMembers(models, 'default').map((m) => m.id)).toEqual([2, 1]);
		expect(tierPrimary(models, 'default')?.id).toBe(2);
		expect(tierPrimary(models, 'default', (m) => m.id !== 2)?.id).toBe(1);
		expect(tierPrimary(models, 'slow')).toBeNull();
	});

	it('lists only tiers with a usable primary, in display order', () => {
		expect(availableTiers(models).map((entry) => [entry.tier, entry.primary.id])).toEqual([['exp', 1], ['default', 2], ['smol', 3]]);
		expect(availableTiers(models, (m) => m.id !== 1).map((entry) => entry.tier)).toEqual(['default', 'smol']);
	});

	it('moves one entry without mutating or leaving the chain', () => {
		const chain = [1, 2, 3];
		expect(moveInChain(chain, 0, 1)).toEqual([2, 1, 3]);
		expect(moveInChain(chain, 2, -1)).toEqual([1, 3, 2]);
		expect(moveInChain(chain, 0, -1)).toEqual([1, 2, 3]);
		expect(moveInChain(chain, 2, 1)).toEqual([1, 2, 3]);
		expect(chain).toEqual([1, 2, 3]);
	});
});

describe('role defaults', () => {
	const models = [
		model(1, { model_kind: 'text', effective_capabilities: { web_search: true } as TierCandidate['capabilities'] }),
		model(2, { model_kind: 'text' }),
		model(3, { model_kind: 'image' }),
		model(4, { model_kind: 'image', is_active: false }),
		model(5, { model_kind: 'embedding', role_defaults: ['embedding'] }),
		model(6, { model_kind: 'text', is_active: false })
	];

	it('offers only models of the matching kind, and web-search text models for search', () => {
		expect(roleCandidates(models, 'search').map((m) => m.id)).toEqual([1]);
		expect(roleCandidates(models, 'image').map((m) => m.id)).toEqual([3]);
		expect(roleCandidates(models, 'embedding').map((m) => m.id)).toEqual([5]);
		expect(roleCandidates(models, 'tts')).toEqual([]);
		expect(tierCandidates(models).map((m) => m.id)).toEqual([1, 2]);
	});

	it('resolves the configured default only while it is usable', () => {
		expect(roleDefault(models, 'embedding')?.id).toBe(5);
		expect(roleDefault(models, 'embedding', () => false)).toBeNull();
		expect(roleDefault(models, 'image')).toBeNull();
	});
});

describe('stored state', () => {
	it('normalizes partial or older responses to every tier and role', () => {
		const normalized = normalizeTiersConfig({ tiers: { default: [3, 'x', 4] }, role_defaults: { image: 9, tts: 'x' } });
		expect(normalized.tiers).toEqual({ exp: [], slow: [], default: [3, 4], smol: [] });
		expect(normalized.role_defaults).toMatchObject({ image: 9, tts: null, search: null });
		expect(normalizeTiersConfig([]).tiers.default).toEqual([]);
	});

	it('round-trips the selected tier and ignores unknown or blocked storage', () => {
		const data: Record<string, string> = {};
		const storage = { getItem: (key: string) => data[key] ?? null, setItem: (key: string, value: string) => { data[key] = value; }, removeItem: (key: string) => { delete data[key]; } };
		persistTier(storage, 'slow');
		expect(readStoredTier(storage)).toBe('slow');
		persistTier(storage, null);
		expect(readStoredTier(storage)).toBeNull();
		data['chat:lastTier'] = 'bogus';
		expect(readStoredTier(storage)).toBeNull();
		expect(() => persistTier({ setItem: () => { throw new Error('blocked'); }, removeItem: () => {} }, 'exp')).not.toThrow();
	});
});
