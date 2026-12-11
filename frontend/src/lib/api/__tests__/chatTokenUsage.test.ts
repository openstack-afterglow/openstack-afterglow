// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { contextFreePercent, contextSegments, tokenUsageFromMessages } from '../chatTokenUsage';
import type { ContextState } from '../chatContracts';

describe('chatTokenUsage', () => {
	it('sums assistant tokens and keeps the last response', () => {
		const usage = tokenUsageFromMessages([
			{ role: 'user', token_prompt: 999 },
			{ role: 'assistant', token_prompt: 100, token_completion: 20 },
			{ role: 'assistant', token_prompt: 150, token_completion: 30 },
			{ role: 'assistant' }
		]);
		expect(usage).toEqual({ conversation: { input: 250, output: 50 }, last: { input: 150, output: 30 }, responses: 2, live: false });
	});

	it('stacks included context components in a stable order', () => {
		const state = {
			context_limit: 1000, input_budget: 800, input_tokens: 300,
			breakdown: { scope: 'preview', complete: true, uncounted: [], components: [
				{ id: 'system_prompt', tokens: 50, measurement: 'tokenizer', count: 1, included: true, items: [] },
				{ id: 'messages', tokens: 200, measurement: 'tokenizer', count: 4, included: true, items: [] },
				{ id: 'deferred_tools', tokens: 500, measurement: 'tokenizer', count: 9, included: false, items: [] }
			] }
		} as unknown as ContextState;
		expect(contextSegments(state).map((segment) => [segment.id, segment.percent])).toEqual([['messages', 20], ['system_prompt', 5]]);
		expect(contextFreePercent(state)).toBe(50);
	});
});
