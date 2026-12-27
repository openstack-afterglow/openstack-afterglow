/**
 * One WebGL 2 context for every image box on the page. A box is drawn into the shared off-screen
 * canvas and copied into its own 2D canvas, so any number of images uses a single context and boxes
 * keep their normal place in scrolling containers and modal dialogs.
 */
import { REVEALS, type EffectParams, type RevealName } from './config';
import { valueNoise, type DotGrid } from './patterns';

export type RGB = [number, number, number];
export interface FrameInput {
	width: number;
	height: number;
	dpr: number;
	/** Wall clock in seconds (grain, glow and front wobble). */
	time: number;
	/** Breathing clock in seconds. */
	clock: number;
	grid: DotGrid;
	params: EffectParams;
	reveal: RevealName;
	shockwave: boolean;
	/** Eased reveal progress; below 0 while waiting. */
	progress: number;
	bg: RGB;
	ink: RGB;
	/** 1 dark, 0 light, in between while the theme crossfades. */
	dark: number;
	dotFade: number;
	cover: boolean;
}
export interface BoxTextures {
	dots: WebGLTexture;
	image: WebGLTexture | null;
	imageWidth: number;
	imageHeight: number;
}

const VERTEX = `#version 300 es
void main() {
	vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
	gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}`;

const FRAGMENT = `#version 300 es
precision highp float;
precision highp int;
uniform sampler2D uDots, uImg, uNoise;
uniform vec2 uSize, uImgSize, uOrigin;
uniform ivec2 uGrid;
uniform float uDpr, uTime, uClock, uPitch, uDot, uScale, uZoom, uBlur, uDisp, uBend, uEdgeGlow, uDotGlow;
uniform float uR, uDark, uDotFade;
uniform int uReveal, uShock, uCover, uHasImg;
uniform vec3 uBg, uInk;
out vec4 outColor;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noiseMap(vec2 p) { return texture(uNoise, p / 1024.0).r; }

vec2 fitted() {
	float k = uCover == 1 ? max(uSize.x / uImgSize.x, uSize.y / uImgSize.y) : min(uSize.x / uImgSize.x, uSize.y / uImgSize.y);
	return uImgSize * k;
}
float baseLod() { return max(0.0, log2(uImgSize.x / (fitted().x * uDpr))); }
vec4 picAt(vec2 q, float lod) {
	vec2 c = uSize * 0.5;
	vec2 uv = (q - c) / (fitted() * (1.0 + uZoom * (1.0 - clamp(uR, 0.0, 1.0)))) + 0.5;
	return textureLod(uImg, uv, lod);
}
/* Read from a moved place: red 30% (by default) further along the move, blue that much less. */
vec3 pic(vec2 q, vec2 move, float lod) {
	vec4 g = picAt(q + move, lod);
	vec3 col = g.rgb;
	if (dot(move, move) > 0.01) {
		col.r = picAt(q + move * (1.0 + uDisp), lod).r;
		col.b = picAt(q + move * (1.0 - uDisp), lod).b;
	}
	return col + uBg * (1.0 - g.a);
}

float dotValue(ivec2 cell) {
	if (cell.x < 0 || cell.y < 0 || cell.x >= uGrid.x || cell.y >= uGrid.y) return 0.0;
	return texelFetch(uDots, cell, 0).r;
}
float edgeDistance(vec2 p) {
	vec2 q = abs(p - uSize * 0.5) - (uSize * 0.5 - 14.0);
	return 14.0 - (length(max(q, 0.0)) + min(max(q.x, q.y), 0.0));
}
vec2 edgeNormal(vec2 p) {
	vec2 rel = p - uSize * 0.5;
	vec2 q = abs(rel) - (uSize * 0.5 - 14.0);
	vec2 n = max(q.x, q.y) > 0.0 ? normalize(max(q, 0.0)) : (q.x > q.y ? vec2(1.0, 0.0) : vec2(0.0, 1.0));
	return n * sign(rel + 0.0001);
}

vec3 waiting(vec2 p, float edge) {
	vec3 col = uBg;
	ivec2 cell = ivec2(floor((p - uOrigin) / uPitch));
	float vignette = 0.45 + 0.55 * smoothstep(8.0, 72.0, edge);
	float cover = 0.0, halo = 0.0;
	for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
		ivec2 c = cell + ivec2(i, j);
		if (c.x < 0 || c.y < 0 || c.x >= uGrid.x || c.y >= uGrid.y) continue;
		float v = dotValue(c);
		float d = length(p - uOrigin - (vec2(c) + 0.5) * uPitch);
		if (i == 0 && j == 0) {
			float radius = mix(0.55, uDot * uPitch, v);
			cover = clamp((radius - d) * uDpr + 0.5, 0.0, 1.0) * mix(0.1, 1.0, v);
		}
		float s = 0.3 * uPitch;
		halo += v * v * exp(-d * d / (2.0 * s * s));
	}
	float shown = vignette * uDotFade;
	col += uInk * halo * uDotGlow * uDark * shown;
	col = mix(col, uInk, cover * shown);
	return col;
}

/* Two layers of rim light, set apart so they never swell together. */
float edgeLight(vec2 p, float d) {
	float angle = atan(p.y - uSize.y * 0.5, p.x - uSize.x * 0.5);
	float breatheOuter = 0.65 + 0.35 * sin(uTime * 6.2831853 / 2.4);
	float arcsOuter = 1.0 + 0.9 * pow(max(0.0, cos(2.0 * (angle - uTime * 6.2831853 / 8.0))), 6.0);
	float outer = (0.35 * exp(-d / 12.0) + 0.55 * exp(-d / 2.5)) * breatheOuter * arcsOuter;
	float breatheInner = 0.65 + 0.35 * sin(uTime * 6.2831853 / 3.7 + 3.1415927);
	float arcsInner = 1.0 + 0.9 * pow(max(0.0, cos(3.0 * (angle + uTime * 6.2831853 / 11.0))), 6.0);
	float g = (d - 6.0) / 3.5;
	float inner = (0.45 * exp(-0.5 * g * g) + 0.12 * exp(-d / 22.0)) * breatheInner * arcsInner;
	return outer + inner;
}

/* Signed distance (px, positive inside) to the reveal front. */
float frontDistance(vec2 p) {
	vec2 c = uSize * 0.5;
	vec2 rel = p - c;
	float hd = length(c);
	float r = length(rel);
	float R = uR;
	if (uReveal == 0) return (1.3 * R - 0.1) * hd - r;
	if (uReveal == 2) {
		float unit = uSize.y / 306.0;
		return R * (c.y + 30.0) + 22.0 * unit * sin(p.x / (44.0 * unit) - 1.8 * uClock) * (1.0 - R) - abs(rel.y);
	}
	if (uReveal == 4) {
		float angle = fract(atan(rel.y, rel.x) / 6.2831853 + 0.25);
		float key = 0.72 * r / hd + 0.28 * angle;
		float slope = length(vec2(0.72 / hd, 0.28 / (6.2831853 * max(r, 8.0))));
		return (1.12 * R - 0.06 - key) / slope;
	}
	if (uReveal == 7) return (1.22 * R - 0.06) * uSize.y - p.y;
	if (uReveal == 8) {
		float s = max(uSize.y / 5.0, 24.0);
		vec2 g = floor(p / s);
		float best = 1e6, start = 0.0;
		for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
			vec2 cell = g + vec2(float(i), float(j));
			vec2 seed = (cell + vec2(hash(cell), hash(cell + 19.7))) * s;
			float d = length(p - seed);
			if (d < best) { best = d; start = 0.55 * hash(cell + 41.3); }
		}
		float grow = clamp((R - start) / (1.0 - start), 0.0, 1.0);
		return grow * s * 1.7 - best - (grow <= 0.0 ? 2.0 : 0.0);
	}
	return 0.0;
}

float mapValue(vec2 p) {
	if (uReveal == 5) return noiseMap(p);
	vec2 q = p / uScale;
	float r = length(p - uSize * 0.5) / uScale;
	float sum = sin(2.6 * q.x + 0.9 * uClock) + sin(3.1 * q.y - 1.1 * uClock) + sin(2.2 * (q.x + q.y) + 0.7 * uClock) + sin(4.4 * r - 1.5 * uClock);
	return 0.5 + 0.125 * sum;
}

void main() {
	vec2 p = vec2(gl_FragCoord.x, uSize.y * uDpr - gl_FragCoord.y) / uDpr;
	float edge = edgeDistance(p);
	vec3 col = waiting(p, edge);
	float R = clamp(uR, 0.0, 1.0);
	float glowFade = uR < 0.0 ? 1.0 : 1.0 - smoothstep(0.0, 0.333, R);
	col += uInk * edgeLight(p, max(edge, 0.0)) * uEdgeGlow * uDark * glowFade * uDotFade;
	if (uR < 0.0 || uHasImg == 0) { outColor = vec4(col, 1.0); return; }

	vec2 c = uSize * 0.5;
	vec2 rel = p - c;
	float hd = length(c);
	float r = length(rel);
	vec2 dir = rel / max(r, 0.001);
	float ending = 1.0 - smoothstep(0.85, 1.0, R);
	vec2 move = vec2(0.0);

	/* Mask and distance to the front. */
	float a = 1.0;
	float sd = 1e5;
	vec2 inward = vec2(0.0);
	bool fronted = uReveal != 1 && uReveal != 3;
	if (uReveal == 5 || uReveal == 6) {
		float threshold = uReveal == 5 ? 1.3 * R - 0.15 : 1.25 * R - 0.1;
		float n = mapValue(p);
		vec2 grad = vec2(mapValue(p + vec2(2.0, 0.0)) - mapValue(p - vec2(2.0, 0.0)), mapValue(p + vec2(0.0, 2.0)) - mapValue(p - vec2(0.0, 2.0))) / 4.0;
		float slope = max(length(grad), 0.002);
		sd = (threshold - n) / slope;
		inward = -grad / slope;
		float soft = uReveal == 5 ? 0.03 : slope / uDpr;
		a = smoothstep(-soft, soft, threshold - n);
	} else if (fronted) {
		sd = frontDistance(p);
		vec2 grad = vec2(frontDistance(p + vec2(1.0, 0.0)) - frontDistance(p - vec2(1.0, 0.0)), frontDistance(p + vec2(0.0, 1.0)) - frontDistance(p - vec2(0.0, 1.0)));
		inward = length(grad) > 0.001 ? normalize(grad) : vec2(0.0);
		a = smoothstep(-1.0, 1.0, sd);
	}

	/* Rounded edge of the box as the bevel of a glass slab. */
	float fall = pow(1.0 - R, 0.7);
	if (edge < 26.0) {
		float k = 1.0 - max(edge, 0.0) / 26.0;
		move -= edgeNormal(p) * uBend * 2.0 * fall * k * k;
	}
	if (fronted && sd >= 0.0 && sd < 20.0) {
		float wobble = 1.0 + 0.67 * (noiseMap(p * 2.0 + vec2(uTime * 40.0, uTime * 23.0)) * 2.0 - 1.0);
		float k = sd / 14.0;
		move += inward * uBend * exp(-k * k) * wobble * ending;
	}

	if (uReveal == 0) {
		float front = max((1.3 * R - 0.1) * hd, 1.0);
		float u = min(r / front, 1.0);
		float k = 0.5 * (1.0 - R);
		move += rel * (1.0 - k + k * u * u) - rel;
		float behind = front - r;
		if (behind > 0.0) move += dir * uBend * 1.5 * sin(behind / 9.0) * exp(-behind / 40.0) * (1.0 - R);
	}

	float ringX = 0.0, strength = 0.0;
	if (uShock == 1) {
		ringX = (r - R * 1.25 * hd) / (0.12 * hd);
		float z = 0.75 * ringX;
		strength = smoothstep(0.0, 0.08, R) * (1.0 - smoothstep(0.55, 1.0, R));
		/* Pushed outward: the point shows what was further in. */
		move -= dir * uBend * 1.6 * 2.33 * z * exp(-z * z) * strength;
	}

	float lod = baseLod() + ((uReveal == 1 || uReveal == 3) ? 0.0 : uBlur * pow(1.0 - R, 0.8));
	if (uReveal == 3) lod = baseLod() + 6.0 * pow(1.0 - R, 1.4);

	vec3 picture;
	/* Where the shockwave's glow may show: the picture that is already in, never the waiting dots. */
	float lit = -1.0;
	if (uReveal == 7) {
		float front = (1.22 * R - 0.06) * uSize.y;
		float band = 0.16 * uSize.y;
		vec2 q = p;
		if (p.y > front - band) {
			float block = max(2.0, floor(mix(2.0, 16.0, clamp((p.y - front + band) / band, 0.0, 1.0)) / 2.0) * 2.0);
			q = (floor(p / block) + 0.5) * block;
		}
		picture = pic(q, move, lod);
	} else if (uReveal == 1) {
		ivec2 cell = ivec2(floor((p - uOrigin) / uPitch));
		vec2 centre = uOrigin + (vec2(cell) + 0.5) * uPitch;
		float v = dotValue(cell);
		float cellLod = max(0.0, log2(uPitch * uImgSize.x / fitted().x));
		vec3 average = pic(centre, move, cellLod);
		float grow = smoothstep(0.0, 0.5, R);
		float radius = mix(mix(0.55, uDot * uPitch, v), uPitch * 0.5, grow);
		float disc = clamp((radius - length(p - centre)) * uDpr + 0.5, 0.0, 1.0);
		vec3 halftone = mix(col, mix(uInk, average, smoothstep(0.0, 0.2, R)), disc * mix(mix(0.1, 1.0, v), 1.0, smoothstep(0.0, 0.3, R)));
		float focus = smoothstep(0.5, 1.0, R);
		vec3 sharp = pic(p, move, baseLod() + 4.5 * (1.0 - focus));
		float filled = smoothstep(0.5, 0.66, R);
		picture = mix(halftone, sharp, filled);
		a = max(disc * step(0.001, R), filled);
		lit = max(disc * smoothstep(0.1, 0.35, R), filled);
	} else {
		picture = pic(p, move, lod);
	}

	if (uReveal == 3) {
		a = smoothstep(0.0, 0.2, R);
		float frame = floor(uTime * 24.0);
		float grain = hash(floor(p / 1.5) + vec2(frame * 13.1, frame * 7.7)) * 2.0 - 1.0;
		picture = clamp(picture + grain * 0.45 * (1.0 - R) * (1.0 - R), 0.0, 1.0);
	}

	col = uReveal == 1 ? mix(col, picture, clamp(a, 0.0, 1.0)) : mix(col, picture, a);

	if (uShock == 1) {
		float t = clamp(ringX / 3.0 + 0.5, 0.0, 1.0) * 3.0;
		vec3 c0 = vec3(0.314, 0.549, 1.0), c1 = vec3(0.627, 0.431, 1.0), c2 = vec3(1.0, 0.431, 0.706), c3 = vec3(1.0, 0.745, 0.549);
		vec3 glow = t < 1.0 ? mix(c0, c1, t) : t < 2.0 ? mix(c1, c2, t - 1.0) : mix(c2, c3, t - 2.0);
		float g = strength * exp(-0.5 * ringX * ringX) * (lit < 0.0 ? a : lit);
		vec3 screened = 1.0 - (1.0 - col) * (1.0 - glow * g * 0.16);
		vec3 tinted = mix(col, glow, g * 0.12);
		col = mix(tinted, screened, uDark);
	}

	if (fronted) {
		float line = exp(-(sd * sd) / 1.6) * ending * step(0.001, R);
		col = mix(col, vec3(1.0), line * mix(0.22, 0.55, uDark));
	}
	outColor = vec4(col, 1.0);
}`;

const UNIFORMS = ['uDots', 'uImg', 'uNoise', 'uSize', 'uImgSize', 'uOrigin', 'uGrid', 'uDpr', 'uTime', 'uClock', 'uPitch', 'uDot', 'uScale', 'uZoom', 'uBlur', 'uDisp', 'uBend', 'uEdgeGlow', 'uDotGlow', 'uR', 'uDark', 'uDotFade', 'uReveal', 'uShock', 'uCover', 'uHasImg', 'uBg', 'uInk'] as const;

export class EffectRenderer {
	readonly canvas: HTMLCanvasElement;
	lost = false;
	private gl: WebGL2RenderingContext;
	private uniforms = {} as Record<(typeof UNIFORMS)[number], WebGLUniformLocation | null>;
	private noise!: WebGLTexture;

	private constructor(canvas: HTMLCanvasElement, gl: WebGL2RenderingContext) {
		this.canvas = canvas;
		this.gl = gl;
		canvas.addEventListener('webglcontextlost', () => { this.lost = true; });
		this.setup();
	}

	static create(): EffectRenderer | null {
		if (typeof document === 'undefined' || typeof WebGL2RenderingContext === 'undefined') return null;
		const canvas = document.createElement('canvas');
		const gl = canvas.getContext('webgl2', { alpha: false, antialias: false, depth: false, stencil: false });
		if (!gl) return null;
		try { return new EffectRenderer(canvas, gl); } catch { return null; }
	}

	private setup(): void {
		const gl = this.gl;
		const program = gl.createProgram()!;
		for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) {
			const shader = gl.createShader(type)!;
			gl.shaderSource(shader, source);
			gl.compileShader(shader);
			if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) ?? 'shader');
			gl.attachShader(program, shader);
		}
		gl.linkProgram(program);
		if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) ?? 'link');
		gl.useProgram(program);
		for (const name of UNIFORMS) this.uniforms[name] = gl.getUniformLocation(program, name);
		gl.uniform1i(this.uniforms.uDots, 0);
		gl.uniform1i(this.uniforms.uImg, 1);
		gl.uniform1i(this.uniforms.uNoise, 2);
		gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
		this.noise = this.noiseTexture();
	}

	/** The dissolve map: two octaves, drawn once at half size (512 texels for 1024px). */
	private noiseTexture(): WebGLTexture {
		const gl = this.gl;
		const size = 512;
		const data = new Uint8Array(size * size);
		for (let y = 0; y < size; y += 1) for (let x = 0; x < size; x += 1) {
			const v = (valueNoise(x / 60, y / 60, 0.5) + 0.5 * valueNoise(x / 30 + 17.3, y / 30 + 9.1, 0.5)) / 1.5;
			data[y * size + x] = Math.max(0, Math.min(255, Math.round(((v - 0.5) * 1.6 + 0.5) * 255)));
		}
		const texture = gl.createTexture()!;
		gl.activeTexture(gl.TEXTURE2);
		gl.bindTexture(gl.TEXTURE_2D, texture);
		gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, size, size, 0, gl.RED, gl.UNSIGNED_BYTE, data);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.MIRRORED_REPEAT);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.MIRRORED_REPEAT);
		return texture;
	}

	createBox(): BoxTextures {
		const gl = this.gl;
		const dots = gl.createTexture()!;
		gl.activeTexture(gl.TEXTURE0);
		gl.bindTexture(gl.TEXTURE_2D, dots);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
		return { dots, image: null, imageWidth: 1, imageHeight: 1 };
	}

	setImage(box: BoxTextures, image: HTMLImageElement): boolean {
		const gl = this.gl;
		const max = Math.min(2048, gl.getParameter(gl.MAX_TEXTURE_SIZE) as number);
		let source: HTMLImageElement | HTMLCanvasElement = image;
		let width = image.naturalWidth, height = image.naturalHeight;
		if (!width || !height) return false;
		if (Math.max(width, height) > max) {
			const k = max / Math.max(width, height);
			const canvas = document.createElement('canvas');
			canvas.width = width = Math.round(width * k);
			canvas.height = height = Math.round(height * k);
			canvas.getContext('2d')?.drawImage(image, 0, 0, width, height);
			source = canvas;
		}
		const texture = gl.createTexture()!;
		gl.activeTexture(gl.TEXTURE1);
		gl.bindTexture(gl.TEXTURE_2D, texture);
		gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
		try {
			gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
		} catch {
			gl.deleteTexture(texture);
			return false;
		}
		gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
		gl.generateMipmap(gl.TEXTURE_2D);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
		gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
		box.image = texture;
		box.imageWidth = width;
		box.imageHeight = height;
		return true;
	}

	release(box: BoxTextures): void {
		this.gl.deleteTexture(box.dots);
		if (box.image) this.gl.deleteTexture(box.image);
		box.image = null;
	}

	/** Draw one box and copy it to the box's own canvas. */
	draw(box: BoxTextures, dots: Uint8Array, frame: FrameInput, target: CanvasRenderingContext2D): void {
		const gl = this.gl;
		const u = this.uniforms;
		const width = target.canvas.width, height = target.canvas.height;
		if (this.canvas.width < width || this.canvas.height < height) {
			this.canvas.width = Math.max(this.canvas.width, width);
			this.canvas.height = Math.max(this.canvas.height, height);
		}
		gl.viewport(0, 0, width, height);
		gl.activeTexture(gl.TEXTURE0);
		gl.bindTexture(gl.TEXTURE_2D, box.dots);
		gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, frame.grid.cols, frame.grid.rows, 0, gl.RED, gl.UNSIGNED_BYTE, dots);
		gl.activeTexture(gl.TEXTURE1);
		gl.bindTexture(gl.TEXTURE_2D, box.image);
		const p = frame.params;
		gl.uniform2f(u.uSize, width / frame.dpr, height / frame.dpr);
		gl.uniform2f(u.uImgSize, box.imageWidth, box.imageHeight);
		gl.uniform2f(u.uOrigin, frame.grid.x0, frame.grid.y0);
		gl.uniform2i(u.uGrid, frame.grid.cols, frame.grid.rows);
		gl.uniform1f(u.uDpr, frame.dpr);
		gl.uniform1f(u.uTime, frame.time);
		gl.uniform1f(u.uClock, frame.clock);
		gl.uniform1f(u.uPitch, frame.grid.pitch);
		gl.uniform1f(u.uDot, p.dot / 100);
		gl.uniform1f(u.uScale, p.scale);
		gl.uniform1f(u.uZoom, p.zoom / 100);
		gl.uniform1f(u.uBlur, (p.blur / 100) * 6);
		gl.uniform1f(u.uDisp, p.dispersion / 100);
		gl.uniform1f(u.uBend, p.bend);
		gl.uniform1f(u.uEdgeGlow, p.edgeGlow / 100);
		gl.uniform1f(u.uDotGlow, p.dotGlow / 100);
		gl.uniform1f(u.uR, frame.progress);
		gl.uniform1f(u.uDark, frame.dark);
		gl.uniform1f(u.uDotFade, frame.dotFade);
		gl.uniform1i(u.uReveal, REVEALS.indexOf(frame.reveal));
		gl.uniform1i(u.uShock, frame.shockwave ? 1 : 0);
		gl.uniform1i(u.uCover, frame.cover ? 1 : 0);
		gl.uniform1i(u.uHasImg, box.image ? 1 : 0);
		gl.uniform3f(u.uBg, ...frame.bg);
		gl.uniform3f(u.uInk, ...frame.ink);
		gl.drawArrays(gl.TRIANGLES, 0, 3);
		target.drawImage(this.canvas, 0, this.canvas.height - height, width, height, 0, 0, width, height);
	}
}
