import { get } from 'svelte/store';
import { afterEach, expect, it } from 'vitest';
import { PATTERNS, REVEALS, SUITED_REVEAL, batchDelay, defaultParams, revealEase } from './config';
import { dotGrid, fillPattern } from './patterns';
import { effectSettings, isChanged, resetEffectSettings, resetPattern, setParam } from './settings';

afterEach(resetEffectSettings);

function sample(name: (typeof PATTERNS)[number], width: number, height: number, t = 1) {
	const params = defaultParams(name);
	const grid = dotGrid(width, height, params.pitch);
	const out = new Uint8Array(grid.cols * grid.rows);
	fillPattern(name, { width, height, scale: params.scale, t, grid }, out);
	return { grid, out };
}

it('ships one pair everywhere with all nine patterns and reveals selectable', () => {
	expect(PATTERNS).toHaveLength(9);
	expect(new Set(PATTERNS.map((name) => SUITED_REVEAL[name]))).toEqual(new Set(REVEALS));
	expect([get(effectSettings).pattern, get(effectSettings).reveal]).toEqual(['fbm', 'halftone']);
	expect(defaultParams('fbm')).toMatchObject({ reveal: 1600, zoom: 8, blur: 30, bend: 8, pitch: 20, dot: 15 });
	expect(defaultParams('snow')).toMatchObject({ pitch: 15, dot: 14, reveal: 1800, dispersion: 35, bend: 8 });
});

it('centres the dot grid and keeps every pattern moving but bounded on small and large boxes', () => {
	expect(dotGrid(610, 790, 20)).toEqual({ cols: 30, rows: 39, pitch: 20, x0: 5, y0: 5 });
	for (const name of PATTERNS) for (const [width, height] of [[200, 260], [600, 772]]) {
		const first = sample(name, width, height, 1).out;
		const later = sample(name, width, height, 2).out;
		expect(Math.max(...first) - Math.min(...first), name).toBeGreaterThan(60);
		expect(first, name).not.toEqual(later);
		expect(sample(name, width, height, 1).out).toEqual(first);
	}
});

it('draws the double helix as two strands', () => {
	const { grid, out } = sample('helix', 600, 306, 0);
	// x = 69px is a quarter turn: the strands are furthest apart, 72px above and below the centre.
	const col = Math.floor((44 * Math.PI / 2 - grid.x0) / grid.pitch);
	const column = Array.from({ length: grid.rows }, (_, row) => out[row * grid.cols + col]);
	const bright = column.map((value, row) => (value > 90 ? grid.y0 + (row + 0.5) * grid.pitch - 153 : null)).filter((y): y is number => y !== null);
	expect(bright.some((y) => y < -45)).toBe(true);
	expect(bright.some((y) => y > 45)).toBe(true);
});

it('eases fast in with a long settle and spreads a batch unevenly', () => {
	expect(revealEase(0)).toBe(0);
	expect(revealEase(1)).toBe(1);
	expect(revealEase(0.25)).toBeGreaterThan(0.7);
	expect(Array.from({ length: 10 }, (_, index) => batchDelay(index))).toEqual([0, 560, 220, 820, 380, 1040, 120, 700, 300, 0]);
});

it('keeps values per pattern and restores a whole pattern', () => {
	setParam('fbm', 'pitch', 30);
	expect(get(effectSettings).params.fbm.pitch).toBe(30);
	expect(get(effectSettings).params.warp.pitch).toBe(20);
	expect([isChanged('fbm'), isChanged('warp')]).toEqual([true, false]);
	resetPattern('fbm');
	expect(isChanged('fbm')).toBe(false);
});
