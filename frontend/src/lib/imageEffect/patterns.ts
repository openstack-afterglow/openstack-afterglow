/**
 * The nine loading patterns. One value 0..1 per dot (never per pixel): the result is uploaded as a
 * one-texel-per-dot texture, and the 2D fallback draws the same numbers.
 */
import type { PatternName } from './config';

export interface DotGrid { cols: number; rows: number; x0: number; y0: number; pitch: number }

/** A square grid centred in the box; `x0, y0` is the top-left corner of the first cell. */
export function dotGrid(width: number, height: number, pitch: number): DotGrid {
	const cols = Math.max(1, Math.floor(width / pitch));
	const rows = Math.max(1, Math.floor(height / pitch));
	return { cols, rows, pitch, x0: (width - cols * pitch) / 2, y0: (height - rows * pitch) / 2 };
}

const fract = (x: number) => x - Math.floor(x);
const clamp01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
export const smoothstep = (a: number, b: number, x: number) => {
	const t = clamp01((x - a) / (b - a));
	return t * t * (3 - 2 * t);
};

export function hash(x: number, y: number, z = 0): number {
	let h = (Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(z | 0, 1442695041)) | 0;
	h = Math.imul(h ^ (h >>> 13), 1274126177);
	return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

export function valueNoise(x: number, y: number, z: number): number {
	const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
	const fx = x - ix, fy = y - iy, fz = z - iz;
	const u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy), w = fz * fz * (3 - 2 * fz);
	const layer = (k: number) => mix(
		mix(hash(ix, iy, k), hash(ix + 1, iy, k), u),
		mix(hash(ix, iy + 1, k), hash(ix + 1, iy + 1, k), u), v);
	return mix(layer(iz), layer(iz + 1), w);
}

/** Four octaves, each twice the frequency and half the amplitude, normalised to 0..1. */
export function fbm(x: number, y: number, z: number): number {
	let sum = 0, amp = 0.5, f = 1;
	for (let i = 0; i < 4; i += 1) {
		sum += amp * valueNoise(x * f + i * 17.3, y * f + i * 9.1, z * f);
		amp /= 2;
		f *= 2;
	}
	return sum / 0.9375;
}

export function plasmaSum(x: number, y: number, r: number, t: number): number {
	return Math.sin(2.6 * x + 0.9 * t) + Math.sin(3.1 * y - 1.1 * t) + Math.sin(2.2 * (x + y) + 0.7 * t) + Math.sin(4.4 * r - 1.5 * t);
}

function segment(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
	const vx = bx - ax, vy = by - ay;
	const k = clamp01(((px - ax) * vx + (py - ay) * vy) / (vx * vx + vy * vy || 1));
	return Math.hypot(px - ax - vx * k, py - ay - vy * k);
}

/** Brightness of the snowfall at a point: six-armed flakes, fine snow behind them, faint noise. */
function snow(x: number, y: number, t: number, height: number, pitch: number, base: number): number {
	const z = Math.max(0.27 * height, 11 * pitch);
	let v = 0.12 * base;

	const g = 0.4 * z;
	const gy = y - 36 * t;
	const gi = Math.floor(x / g), gj = Math.floor(gy / g);
	for (let dj = -1; dj <= 1; dj += 1) for (let di = -1; di <= 1; di += 1) {
		const i = gi + di, j = gj + dj;
		const sx = (i + hash(i, j, 11)) * g, sy = (j + hash(i, j, 12)) * g;
		const d = Math.hypot(x - sx, gy - sy);
		v = Math.max(v, (0.35 + 0.25 * hash(i, j, 13)) * (1 - smoothstep(0.45 * pitch, 0.75 * pitch, d)));
	}

	const fy = y - 18 * t;
	const ci = Math.floor(x / z), cj = Math.floor(fy / z);
	for (let dj = -1; dj <= 1; dj += 1) for (let di = -1; di <= 1; di += 1) {
		const i = ci + di, j = cj + dj;
		const arm = (0.37 + 0.13 * hash(i, j, 3)) * z;
		const cx = (i + 0.25 + 0.5 * hash(i, j, 1)) * z + Math.sin(t * 0.7 + 6.283 * hash(i, j, 4)) * 0.04 * z;
		const cy = (j + 0.25 + 0.5 * hash(i, j, 2)) * z;
		const dx = x - cx, dy = fy - cy;
		const r = Math.hypot(dx, dy);
		if (r > arm + pitch) continue;
		const turn = t * (hash(i, j, 5) - 0.5) * 0.5 + 6.283 * hash(i, j, 6);
		// Fold into one twelfth of a turn: one arm and its branch make all six.
		const sixth = Math.PI / 3;
		const a = Math.abs(fract((Math.atan2(dy, dx) + turn) / sixth + 0.5) - 0.5) * sixth;
		const px = r * Math.cos(a), py = r * Math.sin(a);
		const branch = 0.34 * arm;
		const d = Math.min(
			segment(px, py, 0, 0, arm, 0),
			segment(px, py, arm / 2, 0, arm / 2 + branch / 2, branch * 0.866));
		v = Math.max(v, 1 - smoothstep(0.28 * pitch, 0.62 * pitch, d));
	}
	return v;
}

export interface PatternInput { width: number; height: number; scale: number; t: number; grid: DotGrid }

/** Fill `out` (cols * rows, row-major) with the pattern at breathing-clock time `t`. */
export function fillPattern(name: PatternName, input: PatternInput, out: Uint8Array): void {
	const { width, height, scale, t, grid } = input;
	const { cols, rows, pitch } = grid;
	const unit = height / 306;
	const cx = width / 2, cy = height / 2;
	const nz = t * 0.32;
	for (let row = 0; row < rows; row += 1) {
		const y = grid.y0 + (row + 0.5) * pitch;
		for (let col = 0; col < cols; col += 1) {
			const x = grid.x0 + (col + 0.5) * pitch;
			const qx = x / scale, qy = y / scale;
			const r = Math.hypot(x - cx, y - cy) / scale;
			let v: number;
			if (name === 'warp') {
				const dx = 0.22 * t, dy = -0.1 * t;
				const wx = fbm(qx * 1.1 + dx, qy * 1.1 + dy, nz);
				const wy = fbm(qx * 1.1 + dx + 5.2, qy * 1.1 + dy + 5.2, nz);
				v = smoothstep(0.34, 0.7, fbm(qx + 4 * (wx - 0.5) + 1.6 * dx, qy + 4 * (wy - 0.5) + 1.6 * dy, nz));
			} else {
				const n = fbm(qx, qy, nz);
				if (name === 'ripple') {
					const w = 0.5 + 0.5 * Math.sin(r * 5.2 * Math.PI / 2 - 2.6 * t);
					v = smoothstep(0.15, 0.85, mix(n, w, 0.6) * (0.55 + 0.6 * n));
				} else if (name === 'fbm') {
					v = smoothstep(0.28, 0.74, n);
				} else if (name === 'helix') {
					const phase = x / (44 * unit) - 1.8 * t;
					const offset = 72 * unit * Math.sin(phase);
					const sigma = Math.max(10 * unit, 0.45 * pitch);
					const dy = y - cy;
					const near = 0.5 + 0.5 * Math.cos(phase);
					const one = Math.exp(-(((dy - offset) / sigma) ** 2)) * (0.45 + 0.55 * near);
					const two = Math.exp(-(((dy + offset) / sigma) ** 2)) * (0.45 + 0.55 * (1 - near));
					const rung = col % 2 === 0 && Math.abs(dy) < Math.abs(offset) - sigma * 0.6 ? 0.35 : 0;
					v = Math.max(one, two, rung, 0.12 * n);
				} else if (name === 'grain') {
					const k = t * 2.5 + hash(col, row, 7);
					const step = Math.floor(k);
					const level = mix(hash(col, row, 100 + step), hash(col, row, 101 + step), smoothstep(0, 1, k - step));
					v = mix(n, level, 0.42);
				} else if (name === 'spiral') {
					const s = 0.5 + 0.5 * Math.sin(3 * Math.atan2(y - cy, x - cx) + 5.5 * r - 2.2 * t);
					v = smoothstep(0.12, 0.85, mix(n, s, 0.55) * (0.6 + 0.5 * n));
				} else if (name === 'plasma') {
					v = smoothstep(0.2, 0.8, mix(0.5 + 0.125 * plasmaSum(qx, qy, r, t), n, 0.35));
				} else if (name === 'band') {
					const along = (x / width + y / height) / 2;
					const at = fract(t / 3.3) * 1.5 - 0.25;
					v = 0.5 * n + Math.exp(-(((along - at) / 0.075) ** 2));
				} else {
					v = snow(x, y, t, height, pitch, n);
				}
			}
			out[row * cols + col] = Math.round(clamp01(v) * 255);
		}
	}
}
