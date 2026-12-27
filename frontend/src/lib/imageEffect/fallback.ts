/**
 * Without WebGL 2: dots are arcs on the box's 2D canvas and the picture is revealed with CSS (mask,
 * scale and blur). Bend, dispersion and shockwave are left out.
 */
import type { EffectParams, RevealName } from './config';
import { smoothstep, type DotGrid } from './patterns';

export function drawDots(context: CanvasRenderingContext2D, dots: Uint8Array, grid: DotGrid, options: {
	width: number; height: number; dpr: number; dot: number; bg: string; ink: string; fade: number;
}): void {
	const { width, height, dpr } = options;
	context.setTransform(dpr, 0, 0, dpr, 0, 0);
	context.globalAlpha = 1;
	context.fillStyle = options.bg;
	context.fillRect(0, 0, width, height);
	context.fillStyle = options.ink;
	for (let row = 0; row < grid.rows; row += 1) {
		const y = grid.y0 + (row + 0.5) * grid.pitch;
		for (let col = 0; col < grid.cols; col += 1) {
			const x = grid.x0 + (col + 0.5) * grid.pitch;
			const v = dots[row * grid.cols + col] / 255;
			const edge = Math.min(x, y, width - x, height - y);
			context.globalAlpha = (0.1 + 0.9 * v) * (0.45 + 0.55 * smoothstep(8, 72, edge)) * options.fade;
			context.beginPath();
			context.arc(x, y, 0.55 + ((options.dot / 100) * grid.pitch - 0.55) * v, 0, Math.PI * 2);
			context.fill();
		}
	}
	context.globalAlpha = 1;
}

export interface CssReveal { mask: string; opacity: string; transform: string; filter: string }

export function cssReveal(reveal: RevealName, R: number, params: EffectParams): CssReveal {
	const pct = (value: number) => `${Math.round(value * 1000) / 10}%`;
	let mask = 'none';
	let opacity = 1;
	const radial = (front: number) => `radial-gradient(circle farthest-corner at 50% 50%, black ${pct(front)}, transparent ${pct(front + 0.02)})`;
	switch (reveal) {
		case 'lens': mask = radial(1.3 * R - 0.1); break;
		case 'cell':
		case 'dissolve':
		case 'interference': mask = radial(1.25 * R - 0.08); break;
		case 'halftone':
		case 'denoise': opacity = smoothstep(0, 0.6, R); break;
		case 'unzip': {
			const half = 0.57 * R;
			mask = `linear-gradient(180deg, transparent ${pct(0.5 - half)}, black ${pct(0.5 - half)}, black ${pct(0.5 + half)}, transparent ${pct(0.5 + half)})`;
			break;
		}
		case 'spiralWipe': mask = `conic-gradient(black ${pct(1.12 * R - 0.06)}, transparent ${pct(1.12 * R - 0.04)})`; break;
		case 'stream': mask = `linear-gradient(180deg, black ${pct(1.22 * R - 0.06)}, transparent ${pct(1.22 * R - 0.05)})`; break;
	}
	if (R >= 1) mask = 'none';
	const blur = (params.blur / 100) * 16 * Math.pow(Math.max(0, 1 - R), 0.8);
	return {
		mask,
		opacity: String(opacity),
		transform: R >= 1 ? '' : `scale(${1 + (params.zoom / 100) * (1 - R)})`,
		filter: blur > 0.05 ? `blur(${blur.toFixed(2)}px)` : ''
	};
}
