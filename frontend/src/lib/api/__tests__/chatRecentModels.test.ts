import { describe, expect, it } from 'vitest';
import { quickModels, readRecentModels, rememberRecentModel } from '../chatRecentModels';

function memoryStorage(initial: Record<string, string> = {}) {
	const data = { ...initial };
	return { getItem: (key: string) => data[key] ?? null, setItem: (key: string, value: string) => { data[key] = value; } };
}

describe('chatRecentModels', () => {
	it('keeps the most recent choice first without duplicates and ignores corrupt storage', () => {
		const storage = memoryStorage();
		rememberRecentModel(storage, 1);
		rememberRecentModel(storage, 2);
		expect(rememberRecentModel(storage, 1)).toEqual([1, 2]);
		expect(readRecentModels(memoryStorage({ 'afterglow.chat.recentModels': '{bad' }))).toEqual([]);
		expect(readRecentModels(memoryStorage({ 'afterglow.chat.recentModels': '[3,"x",4.5,5]' }))).toEqual([3, 5]);
	});

	it('survives a storage that refuses writes', () => {
		const storage = { getItem: () => null, setItem: () => { throw new Error('blocked'); } };
		expect(rememberRecentModel(storage, 7)).toEqual([7]);
	});

	it('lists the selected model, then recent ready models, then catalog order, up to the limit', () => {
		const models = [1, 2, 3, 4, 5, 6].map((id) => ({ id, ready: id !== 4 }));
		const ready = (model: { ready: boolean }) => model.ready;
		expect(quickModels(models, 5, [4, 3, 99], ready).map((model) => model.id)).toEqual([5, 3, 1, 2]);
		expect(quickModels(models, null, [], ready, 2).map((model) => model.id)).toEqual([1, 2]);
	});

	it('keeps ranked recommendations ahead of recents and selected model', () => {
		const models = [
			{ id: 1, recommend_rank: 2, ready: true },
			{ id: 2, recommend_rank: 1, ready: true },
			{ id: 3, ready: true },
			{ id: 4, recommend_rank: 3, ready: false }
		];
		expect(quickModels(models, 3, [1], (model) => model.ready).map((model) => model.id)).toEqual([2, 1, 3]);
	});

	it('keeps the current model even when it is not ready, so the check mark stays truthful', () => {
		const models = [{ id: 1, ready: false }, { id: 2, ready: true }];
		expect(quickModels(models, 1, [], (model) => model.ready).map((model) => model.id)).toEqual([1, 2]);
	});
});
