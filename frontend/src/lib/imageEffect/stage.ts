/**
 * One animation loop for every image box. A box draws only while it is on screen and something moves;
 * a finished box is released, leaving the plain <img>.
 */
import { get } from 'svelte/store';
import { DOT_FADE_MS, SHOCKWAVE_REVEALS, THEME_FADE_MS, revealEase, type RevealName } from './config';
import { cssReveal, drawDots } from './fallback';
import { dotGrid, fillPattern, type DotGrid } from './patterns';
import { EffectRenderer, type BoxTextures, type RGB } from './renderer';
import { effectSettings } from './settings';

export interface EffectBoxOptions {
	/** Show the dots at once instead of fading them in (they were already on screen). */
	instant?: boolean;
	cover?: boolean;
}
export interface RevealOptions { delay: number; image: HTMLImageElement; onStart?: () => void; onDone?: () => void }
export interface EffectBox {
	/** Start the arrival of a decoded image after `delay` ms. */
	reveal(options: RevealOptions): void;
	/** Stop the dots where they are. */
	freeze(): void;
	resume(): void;
	destroy(): void;
}

interface Theme { bg: RGB; ink: RGB }
interface Box {
	host: HTMLElement;
	canvas: HTMLCanvasElement;
	context: CanvasRenderingContext2D;
	textures: BoxTextures | null;
	grid: DotGrid | null;
	dots: Uint8Array;
	width: number;
	height: number;
	visible: boolean;
	dirty: boolean;
	frozenAt: number | null;
	born: number;
	cover: boolean;
	theme: Theme;
	from: Theme | null;
	themeAt: number;
	arrival: (RevealOptions & { at: number; started: boolean }) | null;
}

const boxes = new Set<Box>();
let renderer: EffectRenderer | null | undefined;
let frame = 0;
let last = 0;
/** Breathing clock: advanced by elapsed time times speed, so changing speed never jumps. */
let clock = 0;
let reducedQuery: MediaQueryList | null = null;
let themeObserver: MutationObserver | null = null;
let unsubscribe: (() => void) | null = null;
let probe: CanvasRenderingContext2D | null = null;
const arrivals = new Set<(reveal: RevealName, ms: number) => void>();

export function onArrival(listener: (reveal: RevealName, ms: number) => void): () => void {
	arrivals.add(listener);
	return () => arrivals.delete(listener);
}

export function prefersReducedMotion(): boolean {
	return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function rgb(color: string): RGB {
	probe ??= Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
	if (!probe) return [0.5, 0.5, 0.5];
	probe.clearRect(0, 0, 1, 1);
	probe.fillStyle = color;
	probe.fillRect(0, 0, 1, 1);
	const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
	return [r / 255, g / 255, b / 255];
}
/**
 * The box names the product's tokens as `--fx-bg` / `--fx-ink`. Custom properties hold the new theme as
 * soon as the class changes; `background-color` itself is still mid-transition at that moment.
 */
function readTheme(host: HTMLElement): Theme {
	const style = getComputedStyle(host);
	return {
		bg: rgb(style.getPropertyValue('--fx-bg').trim() || style.backgroundColor),
		ink: rgb(style.getPropertyValue('--fx-ink').trim() || style.color)
	};
}
const lerp = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const luminance = ([r, g, b]: RGB) => 0.2126 * r + 0.7152 * g + 0.0722 * b;
const css = ([r, g, b]: RGB) => `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)})`;

function retheme(): void {
	const now = performance.now();
	for (const box of boxes) {
		const next = readTheme(box.host);
		if (String(next.bg) === String(box.theme.bg) && String(next.ink) === String(box.theme.ink)) continue;
		box.from = box.theme;
		box.theme = next;
		box.themeAt = now;
		box.dirty = true;
	}
	schedule();
}

function listen(): void {
	reducedQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)') ?? null;
	reducedQuery?.addEventListener?.('change', redraw);
	themeObserver = new MutationObserver(retheme);
	themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] });
	unsubscribe = effectSettings.subscribe(redraw);
}
function unlisten(): void {
	reducedQuery?.removeEventListener?.('change', redraw);
	themeObserver?.disconnect();
	unsubscribe?.();
	reducedQuery = themeObserver = unsubscribe = null;
}
function redraw(): void {
	for (const box of boxes) box.dirty = true;
	schedule();
}
function schedule(): void {
	if (!frame && boxes.size) frame = requestAnimationFrame(tick);
}

function resize(box: Box): void {
	const width = box.host.clientWidth, height = box.host.clientHeight;
	const dpr = Math.min(2, window.devicePixelRatio || 1);
	if (!width || !height) return;
	const w = Math.round(width * dpr), h = Math.round(height * dpr);
	if (box.canvas.width !== w || box.canvas.height !== h) {
		box.canvas.width = w;
		box.canvas.height = h;
	}
	box.width = width;
	box.height = height;
	box.dirty = true;
}

function tick(now: number): void {
	frame = 0;
	const state = get(effectSettings);
	const params = state.params[state.pattern];
	const reduced = prefersReducedMotion();
	const elapsed = last ? Math.min(0.1, (now - last) / 1000) : 0;
	last = now;
	if (!reduced) clock += elapsed * (params.breathing / 100);
	let again = false;

	for (const box of boxes) {
		const arrival = box.arrival;
		let progress = -1;
		if (arrival) {
			const since = now - arrival.at - arrival.delay;
			if (since >= 0) {
				if (!arrival.started) {
					arrival.started = true;
					arrival.onStart?.();
					for (const listener of arrivals) listener(state.reveal, params.reveal);
				}
				progress = revealEase(since / params.reveal);
				if (since >= params.reveal) {
					finish(box);
					continue;
				}
			}
			again = true;
		}
		const fading = box.from !== null && now - box.themeAt < THEME_FADE_MS;
		const moving = box.frozenAt === null && !reduced;
		const fadingIn = now - box.born < DOT_FADE_MS;
		if (!box.visible) continue;
		const animate = arrival !== null || moving || fading || fadingIn;
		if (animate) again = true;
		if (!animate && !box.dirty) continue;
		if (!box.width || !box.height) resize(box);
		if (!box.width || !box.height) continue;
		box.dirty = false;

		const mixed = box.from && fading ? (now - box.themeAt) / THEME_FADE_MS : 1;
		const theme = mixed < 1 ? { bg: lerp(box.from!.bg, box.theme.bg, mixed), ink: lerp(box.from!.ink, box.theme.ink, mixed) } : box.theme;
		const darkOf = (value: Theme) => (luminance(value.bg) < 0.5 ? 1 : 0);
		const dark = mixed < 1 ? darkOf(box.from!) + (darkOf(box.theme) - darkOf(box.from!)) * mixed : darkOf(box.theme);
		if (!fading) box.from = null;

		const grid = dotGrid(box.width, box.height, params.pitch);
		if (!box.grid || box.dots.length !== grid.cols * grid.rows) box.dots = new Uint8Array(grid.cols * grid.rows);
		box.grid = grid;
		const boxClock = reduced ? 0 : box.frozenAt ?? clock;
		fillPattern(state.pattern, { width: box.width, height: box.height, scale: params.scale, t: boxClock, grid }, box.dots);
		const dotFade = Math.min(1, (now - box.born) / DOT_FADE_MS);
		const dpr = box.canvas.width / box.width;

		if (box.textures && renderer && !renderer.lost) {
			renderer.draw(box.textures, box.dots, {
				width: box.width, height: box.height, dpr, time: box.frozenAt === null ? now / 1000 : 0, clock: boxClock, grid, params,
				reveal: state.reveal, shockwave: SHOCKWAVE_REVEALS.has(state.reveal), progress, bg: theme.bg, ink: theme.ink, dark, dotFade, cover: box.cover
			}, box.context);
		} else {
			drawDots(box.context, box.dots, grid, { width: box.width, height: box.height, dpr, dot: params.dot, bg: css(theme.bg), ink: css(theme.ink), fade: dotFade });
			if (arrival && progress >= 0) styleImage(arrival.image, cssReveal(state.reveal, progress, params));
		}
	}
	if (again) schedule(); else last = 0;
}

function styleImage(image: HTMLImageElement, style: ReturnType<typeof cssReveal> | null): void {
	image.style.opacity = style?.opacity ?? '';
	image.style.transform = style?.transform ?? '';
	image.style.filter = style?.filter ?? '';
	image.style.maskImage = style && style.mask !== 'none' ? style.mask : '';
}

function finish(box: Box): void {
	const arrival = box.arrival!;
	box.arrival = null;
	styleImage(arrival.image, null);
	release(box);
	arrival.onDone?.();
}

function release(box: Box): void {
	if (box.textures && renderer) renderer.release(box.textures);
	box.textures = null;
	boxes.delete(box);
	if (!boxes.size) {
		unlisten();
		if (frame) cancelAnimationFrame(frame);
		frame = 0;
		last = 0;
	}
}

/**
 * `host` is the positioned box (its CSS background and colour are the theme), `canvas` fills it.
 * Returns null where there is no 2D canvas at all; the caller then shows the image plainly.
 */
export function createEffectBox(host: HTMLElement, canvas: HTMLCanvasElement, options: EffectBoxOptions = {}): EffectBox | null {
	if (typeof CanvasRenderingContext2D === 'undefined' || typeof requestAnimationFrame !== 'function') return null;
	let context: CanvasRenderingContext2D | null = null;
	try { context = canvas.getContext('2d'); } catch { return null; }
	if (!context) return null;
	if (renderer === undefined || renderer?.lost) {
		// Textures of a lost context cannot be used by its replacement; those boxes finish on 2D.
		for (const other of boxes) other.textures = null;
		renderer = EffectRenderer.create();
	}
	const now = performance.now();
	const box: Box = {
		host, canvas, context, textures: renderer ? renderer.createBox() : null, grid: null, dots: new Uint8Array(0),
		width: 0, height: 0, visible: true, dirty: true, frozenAt: null, born: options.instant ? now - DOT_FADE_MS : now,
		cover: options.cover ?? false, theme: readTheme(host), from: null, themeAt: 0, arrival: null
	};
	if (!boxes.size) listen();
	boxes.add(box);

	const sizes = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => { resize(box); schedule(); });
	sizes?.observe(host);
	const seen = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver((entries) => {
		box.visible = entries.at(-1)?.isIntersecting ?? true;
		if (box.visible) box.dirty = true;
		schedule();
	});
	seen?.observe(host);
	resize(box);
	schedule();

	return {
		reveal(next) {
			if (!boxes.has(box)) return;
			if (box.textures && renderer && !renderer.lost) {
				if (renderer.setImage(box.textures, next.image)) next.image.style.opacity = '0';
				else { renderer.release(box.textures); box.textures = null; }
			}
			if (!box.textures) next.image.style.opacity = '0';
			box.frozenAt = null;
			box.arrival = { ...next, at: performance.now(), started: false };
			schedule();
		},
		freeze() {
			box.frozenAt ??= clock;
			box.dirty = true;
			schedule();
		},
		resume() {
			box.frozenAt = null;
			box.dirty = true;
			schedule();
		},
		destroy() {
			sizes?.disconnect();
			seen?.disconnect();
			if (box.arrival) styleImage(box.arrival.image, null);
			box.arrival = null;
			if (boxes.has(box)) release(box);
		}
	};
}
