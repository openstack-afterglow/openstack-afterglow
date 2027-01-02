import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DECODE_HIGHLIGHT, DECODE_MAX, decodeStream, planDecode, scrambleGlyph } from '../decodeStream';

const registry = new Map<string, Set<Range>>();

function mount(html = '') {
	const parent = document.createElement('div');
	const node = document.createElement('div');
	node.innerHTML = html;
	parent.append(node);
	document.body.append(parent);
	return { parent, node };
}
const flush = () => new Promise<void>((resolve) => queueMicrotask(resolve));
const glyphs = (parent: HTMLElement) => parent.querySelectorAll('.decode-glyph');

beforeEach(() => {
	registry.clear();
	vi.stubGlobal('CSS', { highlights: registry });
	vi.stubGlobal('Highlight', Set);
	Range.prototype.getClientRects = () => [{ left: 0, top: 0, width: 8, height: 16 }] as unknown as DOMRectList;
});
afterEach(() => {
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	delete (Range.prototype as { getClientRects?: unknown }).getClientRects;
});

describe('planDecode', () => {
	it('resolves new characters left to right within a bounded delay and tail', () => {
		const plan = planDecode([], 0, 100, 1000);
		expect(plan).toHaveLength(DECODE_MAX);
		expect(plan[0].index).toBe(100 - DECODE_MAX);
		for (let i = 1; i < plan.length; i += 1) expect(plan[i].resolveAt).toBeGreaterThanOrEqual(plan[i - 1].resolveAt);
		expect(plan.at(-1)!.resolveAt - 1000).toBeLessThanOrEqual(210);
	});
	it('forgets characters that vanished when markdown syntax collapsed', () => {
		expect(planDecode(planDecode([], 0, 6, 0), 6, 4, 1).every((glyph) => glyph.index < 4)).toBe(true);
	});
	it('scrambles with glyphs of a similar width', () => {
		expect(scrambleGlyph('한', () => 0)).toMatch(/[가-힣]/);
		expect(scrambleGlyph('a', () => 0)).toMatch(/[A-Z]/);
	});
});

describe('decodeStream', () => {
	it('keeps the real text in the DOM, skips code and links, and cleans up', async () => {
		const { parent, node } = mount();
		const action = decodeStream(node, { active: true });
		await flush();
		node.innerHTML = '<p>Hi <code>x = 1</code> <a href="#">go</a> ok</p>';
		await flush();
		expect(node.textContent).toBe('Hi x = 1 go ok');
		expect(node.innerHTML).toBe('<p>Hi <code>x = 1</code> <a href="#">go</a> ok</p>');
		expect(glyphs(parent)).toHaveLength(4); // H, i, o, k
		expect(parent.querySelector('.decode-layer')!.getAttribute('aria-hidden')).toBe('true');
		expect(parent.querySelector('.decode-layer')!.textContent).toBe('');
		expect(registry.get(DECODE_HIGHLIGHT)!.size).toBe(4);
		action.update({ active: false });
		expect(parent.querySelector('.decode-layer')).toBeNull();
		expect(registry.get(DECODE_HIGHLIGHT)!.size).toBe(0);
		expect(node.textContent).toBe('Hi x = 1 go ok');
	});

	it('does nothing for history', async () => {
		const { parent, node } = mount('<p>old answer</p>');
		decodeStream(node, { active: false });
		await flush();
		node.append(' more');
		await flush();
		expect(parent.querySelector('.decode-layer')).toBeNull();
	});

	it('does not replay a long answer that is already on screen', async () => {
		const { parent, node } = mount(`<p>${'word '.repeat(60)}</p>`);
		const action = decodeStream(node, { active: true });
		await flush();
		expect(glyphs(parent)).toHaveLength(0);
		action.destroy();
	});

	it('does nothing when motion is reduced', async () => {
		vi.stubGlobal('matchMedia', () => ({ matches: true }));
		const { parent, node } = mount();
		decodeStream(node, { active: true });
		await flush();
		node.textContent = 'fresh';
		await flush();
		expect(parent.querySelector('.decode-layer')).toBeNull();
		expect(node.textContent).toBe('fresh');
	});
});
