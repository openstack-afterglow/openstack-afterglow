/**
 * Decode effect for streaming chat text (DESIGN.md "Motion").
 *
 * The message DOM is never edited: the real characters stay where they are (selection, copy and
 * screen readers read them), are painted transparent through the CSS Custom Highlight API, and an
 * aria-hidden layer draws a scrambled glyph over each one until it resolves. Without that API the
 * text simply appears.
 */
import { prefersReducedMotion } from './motion';

export const DECODE_HIGHLIGHT = 'afterglow-decode';
/** Most characters scrambled at once; a larger burst shows its head immediately. */
export const DECODE_MAX = 24;
const HOLD_MS = 70;
const SPREAD_MS = 140;
const TICK_MS = 45;
/** Text present when the effect first looks at a message beyond this is history, not a delta. */
const BASELINE_LIMIT = 80;
/** Code, math, links, diagrams and controls are shown directly. */
const SKIP = 'pre, code, a, button, svg, .katex, .math-inline, .math-display, .mermaid-diagram';

const LATIN = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#%&*+=?';
/** A glyph of the same script, so it fits the cell of the character it covers. */
export function scrambleGlyph(real: string, random: () => number = Math.random): string {
	const code = real.charCodeAt(0);
	const pick = (from: number, size: number) => String.fromCharCode(from + (Math.floor(random() * size) % size));
	if (code >= 0xac00 && code <= 0xd7a3) return pick(0xac00, 0xd7a4 - 0xac00);
	if (code >= 0x3040 && code <= 0x30ff) return pick(0x30a1, 0x5a);
	if (code >= 0x3400 && code <= 0x9fff) return pick(0x4e00, 0x200);
	return LATIN[Math.floor(random() * LATIN.length) % LATIN.length];
}

export interface PendingGlyph {
	/** Index among the non-whitespace characters of the rendered message. */
	index: number;
	resolveAt: number;
}

/** Queue the characters between `seen` and `total`; they resolve left to right within ~210 ms. */
export function planDecode(
	pending: PendingGlyph[],
	seen: number,
	total: number,
	now: number,
): PendingGlyph[] {
	const kept = pending.filter((glyph) => glyph.index < total && glyph.resolveAt > now);
	if (total <= seen) return kept;
	const first = Math.max(seen, total - DECODE_MAX);
	const floor = kept.at(-1)?.resolveAt ?? 0;
	for (let index = first; index < total; index += 1) {
		const resolveAt = now + HOLD_MS + (SPREAD_MS * (index - first)) / Math.max(1, total - first);
		kept.push({ index, resolveAt: Math.max(floor, resolveAt) });
	}
	return kept.slice(-DECODE_MAX);
}

type Registry = { get(name: string): Set<Range> | undefined; set(name: string, value: unknown): void };

function highlightSet(): Set<Range> | null {
	const registry = (globalThis.CSS as unknown as { highlights?: Registry } | undefined)?.highlights;
	const Ctor = (globalThis as unknown as { Highlight?: new () => Set<Range> }).Highlight;
	if (!registry || !Ctor) return null;
	let set = registry.get(DECODE_HIGHLIGHT);
	if (!set) {
		set = new Ctor();
		registry.set(DECODE_HIGHLIGHT, set);
	}
	return set;
}

export interface DecodeParams {
	/** True only while this message is still streaming. */
	active: boolean;
}

/** `use:decodeStream={{ active }}` on the element whose text streams in. */
export function decodeStream(node: HTMLElement, params: DecodeParams) {
	let active = params.active;
	let seen: number | null = null;
	let pending: PendingGlyph[] = [];
	let layer: HTMLSpanElement | null = null;
	let observer: MutationObserver | null = null;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let ranges: Range[] = [];

	const textNodes = (): Text[] => {
		const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
		const found: Text[] = [];
		while (walker.nextNode()) found.push(walker.currentNode as Text);
		return found;
	};
	// Cached per node: a delta only changes the tail, so earlier blocks are not rescanned.
	const counts = new WeakMap<Text, { data: string; count: number }>();
	const countOf = (text: Text): number => {
		const data = text.data;
		const cached = counts.get(text);
		if (cached?.data === data) return cached.count;
		let count = 0;
		for (let i = 0; i < data.length; i += 1) {
			const code = data.charCodeAt(i);
			if (code !== 32 && code !== 10 && code !== 9 && code !== 13) count += 1;
		}
		counts.set(text, { data, count });
		return count;
	};
	const total = (nodes: Text[] = textNodes()): number => nodes.reduce((sum, text) => sum + countOf(text), 0);

	function clearPaint() {
		const set = highlightSet();
		for (const range of ranges) set?.delete(range);
		ranges = [];
		layer?.replaceChildren();
	}

	function paint() {
		clearTimeout(timer);
		clearPaint();
		const set = highlightSet();
		const host = node.parentElement;
		if (!set || !host || !layer) return;
		const now = performance.now();
		pending = pending.filter((glyph) => glyph.resolveAt > now);
		if (!pending.length) return;
		const wanted = new Set(pending.map((glyph) => glyph.index));
		const nodes = textNodes();
		const origin = layer.getBoundingClientRect();
		// Walk from the end so a long answer only inspects its tail.
		let end = total(nodes);
		const lowest = pending[0].index;
		for (let at = nodes.length - 1; at >= 0 && end > lowest; at -= 1) {
			const text = nodes[at];
			const parent = text.parentElement;
			let index = end;
			end -= countOf(text);
			if (!parent || parent.closest(SKIP)) continue;
			let style: CSSStyleDeclaration | null = null;
			for (let offset = text.data.length - 1; offset >= 0; offset -= 1) {
				const real = text.data[offset];
				if (' \n\t\r'.includes(real)) continue;
				index -= 1;
				// Surrogate halves (emoji) are never split.
				if (!wanted.has(index) || /[\ud800-\udfff]/.test(real)) continue;
				const range = document.createRange();
				range.setStart(text, offset);
				range.setEnd(text, offset + 1);
				const rect = range.getClientRects?.()[0];
				if (!rect?.width) continue;
				style ??= getComputedStyle(parent);
				const glyph = document.createElement('span');
				glyph.className = 'decode-glyph';
				glyph.dataset.glyph = scrambleGlyph(real);
				glyph.style.cssText = `left:${rect.left - origin.left}px;top:${rect.top - origin.top}px;width:${rect.width}px;height:${rect.height}px;line-height:${rect.height}px;font-family:${style.fontFamily};font-size:${style.fontSize};font-weight:${style.fontWeight};font-style:${style.fontStyle};color:${style.color}`;
				layer.append(glyph);
				set.add(range);
				ranges.push(range);
			}
		}
		timer = setTimeout(paint, TICK_MS);
	}

	function changed() {
		const length = total();
		pending = planDecode(pending, seen ?? length, length, performance.now());
		seen = length;
		paint();
	}

	function start() {
		if (observer || !node.parentElement || prefersReducedMotion() || !highlightSet()) return;
		const length = total();
		seen = length > BASELINE_LIMIT ? length : 0;
		layer = document.createElement('span');
		layer.className = 'decode-layer';
		layer.setAttribute('aria-hidden', 'true');
		node.parentElement.append(layer);
		observer = new MutationObserver(changed);
		observer.observe(node, { childList: true, characterData: true, subtree: true });
		if (length) changed();
	}

	function stop() {
		observer?.disconnect();
		observer = null;
		clearTimeout(timer);
		clearPaint();
		layer?.remove();
		layer = null;
		pending = [];
		seen = null;
	}

	// The layer is appended to the parent, which may not be attached yet when the action runs.
	if (active) queueMicrotask(() => active && start());

	return {
		update(next: DecodeParams) {
			if (next.active === active) return;
			active = next.active;
			if (active) start();
			else stop();
		},
		destroy() {
			active = false;
			stop();
		},
	};
}
