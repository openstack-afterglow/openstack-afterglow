import { describe, expect, it } from 'vitest';
import { defaultChatModel, groupModelProviders } from '../modelCatalog';

describe('defaultChatModel', () => {
	it('prefers the default tier primary, falling through its chain to the first usable model', () => {
		const models = [
			{ id: 1, model_name: 'one', display_name: 'One', tiers: [{ tier: 'default' as const, position: 2 }] },
			{ id: 2, model_name: 'two', display_name: 'Two', tiers: [{ tier: 'default' as const, position: 1 }] },
			{ id: 3, model_name: 'three', display_name: 'Three', tiers: [{ tier: 'smol' as const, position: 1 }] }
		];
		expect(defaultChatModel(models)?.id).toBe(2);
		expect(defaultChatModel(models, (model) => model.id !== 2)?.id).toBe(1);
		expect(defaultChatModel(models, (model) => model.id === 3)?.id).toBe(3);
	});

	it('uses the first usable model when no default tier is configured', () => {
		const models = [{ id: 1, model_name: 'one', display_name: 'One' }, { id: 2, model_name: 'two', display_name: 'Two' }];
		expect(defaultChatModel(models, (model) => model.id === 2)?.id).toBe(2);
	});

	it('returns null when no model is ready', () => {
		expect(defaultChatModel([{ id: 1, model_name: 'one', display_name: 'One' }], () => false)).toBeNull();
	});
});

describe('groupModelProviders', () => {
	const models = [
		{ id: 1, provider_id: 8, model_name: 'first', display_name: 'First provider, second model', display_order: 2 },
		{ id: 3, provider_id: 2, model_name: 'other', display_name: 'Other provider', display_order: 1 },
		{ id: 2, provider_id: 8, model_name: 'last', display_name: 'First provider, first model', display_order: 1 }
	];

	it('applies Lumen provider-local ranks across combined lists without moving provider groups', () => {
		expect(groupModelProviders(models).map((group) => group.models.map((row) => row.id))).toEqual([[2, 1], [3]]);
		expect(models.map((row) => row.id)).toEqual([1, 3, 2]);
	});

	it('preserves legacy input order when ranks are absent or incomplete', () => {
		const rows = models.map((row) => row.id === 2 ? { ...row, display_order: undefined } : row);
		expect(groupModelProviders(rows).map((group) => group.models.map((row) => row.id))).toEqual([[1, 2], [3]]);
	});
});
