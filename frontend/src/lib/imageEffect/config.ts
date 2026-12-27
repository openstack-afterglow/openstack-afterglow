/**
 * Numbers of the generated-image wait and arrival. The pair in `IMAGE_EFFECT_PAIR` is used in every
 * place; any pattern works with any reveal. Development builds can tune the values in the panel.
 */
export const PATTERNS = ['ripple', 'fbm', 'helix', 'grain', 'spiral', 'warp', 'plasma', 'band', 'snow'] as const;
export const REVEALS = ['lens', 'halftone', 'unzip', 'denoise', 'spiralWipe', 'dissolve', 'interference', 'stream', 'cell'] as const;
export type PatternName = (typeof PATTERNS)[number];
export type RevealName = (typeof REVEALS)[number];

export const IMAGE_EFFECT_PAIR: { pattern: PatternName; reveal: RevealName } = { pattern: 'fbm', reveal: 'halftone' };

/** The reveal each pattern suits (used by the panel gallery). */
export const SUITED_REVEAL: Record<PatternName, RevealName> = {
	ripple: 'lens', fbm: 'halftone', helix: 'unzip', grain: 'denoise', spiral: 'spiralWipe',
	warp: 'dissolve', plasma: 'interference', band: 'stream', snow: 'cell'
};
export const SHOCKWAVE_REVEALS: ReadonlySet<RevealName> = new Set(['halftone', 'denoise', 'cell']);

export interface EffectParams {
	breathing: number;
	reveal: number;
	pitch: number;
	dot: number;
	scale: number;
	zoom: number;
	blur: number;
	dispersion: number;
	bend: number;
	edgeGlow: number;
	dotGlow: number;
}
export interface ParamRow { key: keyof EffectParams; label: string; unit: string; min: number; max: number; darkOnly?: boolean }

export const PARAM_ROWS: readonly ParamRow[] = [
	{ key: 'breathing', label: 'Breathing', unit: '%', min: 0, max: 300 },
	{ key: 'reveal', label: 'Reveal time', unit: 'ms', min: 400, max: 3000 },
	{ key: 'pitch', label: 'Dot pitch', unit: 'px', min: 12, max: 36 },
	{ key: 'dot', label: 'Dot size', unit: '%', min: 5, max: 30 },
	{ key: 'scale', label: 'Noise scale', unit: 'px', min: 80, max: 360 },
	{ key: 'zoom', label: 'Zoom in', unit: '%', min: 0, max: 30 },
	{ key: 'blur', label: 'Blur in', unit: '%', min: 0, max: 100 },
	{ key: 'dispersion', label: 'Dispersion', unit: '%', min: 0, max: 100 },
	{ key: 'bend', label: 'Edge bend', unit: 'px', min: 0, max: 20 },
	{ key: 'edgeGlow', label: 'Edge glow', unit: '%', min: 0, max: 100, darkOnly: true },
	{ key: 'dotGlow', label: 'Dot glow', unit: '%', min: 0, max: 100, darkOnly: true }
];

export const BASE_PARAMS: Readonly<EffectParams> = {
	breathing: 100, reveal: 1400, pitch: 20, dot: 15, scale: 180, zoom: 10, blur: 50, dispersion: 30, bend: 6, edgeGlow: 30, dotGlow: 40
};
export const PATTERN_OVERRIDES: Record<PatternName, Partial<EffectParams>> = {
	fbm: { reveal: 1600, zoom: 8, blur: 30, bend: 8 },
	warp: { scale: 220, breathing: 120, reveal: 1600, blur: 70 },
	snow: { pitch: 15, dot: 14, reveal: 1800, dispersion: 35, bend: 8 },
	ripple: { breathing: 90, reveal: 1600, zoom: 6, dispersion: 35 },
	band: { breathing: 110, reveal: 1300, zoom: 8, bend: 8 },
	plasma: { scale: 200, reveal: 1600 },
	helix: { pitch: 18, breathing: 110, dispersion: 25 },
	grain: { pitch: 16, dot: 13, reveal: 1800, zoom: 12, blur: 30, dispersion: 25, bend: 8 },
	spiral: { breathing: 120, reveal: 1500, dispersion: 35 }
};
export function defaultParams(pattern: PatternName): EffectParams {
	return { ...BASE_PARAMS, ...PATTERN_OVERRIDES[pattern] };
}

/** An image ready this soon appears directly, so the waiting state never flashes. */
export const DIRECT_THRESHOLD_MS = 300;
export const REFINING_AFTER_MS = 1300;
export const DOT_FADE_MS = 500;
export const DIRECT_FADE_MS = 200;
export const THEME_FADE_MS = 480;
export const BOX_RADIUS_PX = 14;

/** Uneven arrival of a batch (3 x 3 order). */
export const BATCH_DELAYS_MS = [0, 560, 220, 820, 380, 1040, 120, 700, 300] as const;
export function batchDelay(index: number): number {
	return BATCH_DELAYS_MS[((index % BATCH_DELAYS_MS.length) + BATCH_DELAYS_MS.length) % BATCH_DELAYS_MS.length];
}

/** CSS cubic-bezier as a function of time 0..1. */
export function cubicBezier(x1: number, y1: number, x2: number, y2: number): (x: number) => number {
	const curve = (a: number, b: number, s: number) => 3 * a * s * (1 - s) ** 2 + 3 * b * s * s * (1 - s) + s ** 3;
	return (x) => {
		if (x <= 0) return 0;
		if (x >= 1) return 1;
		let low = 0;
		let high = 1;
		for (let i = 0; i < 24; i += 1) {
			const mid = (low + high) / 2;
			if (curve(x1, x2, mid) < x) low = mid; else high = mid;
		}
		return curve(y1, y2, (low + high) / 2);
	};
}
export const revealEase = cubicBezier(0.16, 1, 0.3, 1);
