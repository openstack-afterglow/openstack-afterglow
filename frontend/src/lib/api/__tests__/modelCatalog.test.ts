import { describe, expect, it } from 'vitest';
import { defaultChatModel } from '../modelCatalog';

describe('defaultChatModel', () => {
	it('prefers the ready admin default, then the first ranked model', () => {
		const models = [
			{ id: 1, model_name: 'one', display_name: 'One', recommend_rank: 2 },
			{ id: 2, model_name: 'two', display_name: 'Two', recommend_rank: 1 },
			{ id: 3, model_name: 'three', display_name: 'Three', is_default_chat: true }
		];
		expect(defaultChatModel(models)?.id).toBe(3);
		expect(defaultChatModel(models, (model) => model.id !== 3)?.id).toBe(2);
	});

	it('returns null when no model is ready', () => {
		expect(defaultChatModel([{ id: 1, model_name: 'one', display_name: 'One' }], () => false)).toBeNull();
	});
});
