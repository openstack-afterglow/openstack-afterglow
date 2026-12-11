import { describe, expect, it } from 'vitest';
import { defaultChatModel } from '../modelCatalog';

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
