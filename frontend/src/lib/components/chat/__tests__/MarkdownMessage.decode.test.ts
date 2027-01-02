import { cleanup, render } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import MarkdownMessage from '../MarkdownMessage.svelte';

beforeEach(() => {
	vi.stubGlobal('CSS', { highlights: new Map() });
	vi.stubGlobal('Highlight', Set);
});
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

describe('MarkdownMessage decode wiring', () => {
	it('decorates only a streaming answer and keeps the real text', async () => {
		const history = render(MarkdownMessage, { content: 'old **answer**' });
		await Promise.resolve();
		expect(history.container.querySelector('.decode-layer')).toBeNull();
		cleanup();
		const live = render(MarkdownMessage, { content: 'new **answer**', streaming: true });
		await Promise.resolve();
		expect(live.container.querySelector('.decode-layer')?.getAttribute('aria-hidden')).toBe('true');
		expect(live.container.querySelector('.md-body')?.textContent?.trim()).toBe('new answer');
		await live.rerender({ content: 'new **answer**', streaming: false });
		expect(live.container.querySelector('.decode-layer')).toBeNull();
	});
});
