import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.resetModules(); document.body.innerHTML = ''; document.documentElement.className = ''; });

it('repaints the dots in the new theme while the CSS background is still transitioning', async () => {
	const filled: string[] = [];
	let style = '';
	/* A 2D canvas that records fills and reports the last one back as the sampled pixel. */
	vi.stubGlobal('CanvasRenderingContext2D', class {});
	vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(((type: string) => type !== '2d' ? null : {
		set fillStyle(value: string) { style = value; },
		get fillStyle() { return style; },
		fillRect() { filled.push(style); },
		getImageData: () => ({ data: new Uint8ClampedArray([...(style.startsWith('#')
			? (style.slice(1).match(/../g) ?? []).map((part) => parseInt(part, 16))
			: (style.match(/\d+/g) ?? []).slice(0, 3).map(Number)), 255]) }),
		clearRect() {}, setTransform() {}, beginPath() {}, arc() {}, fill() {}
	}) as never);
	const frames: FrameRequestCallback[] = [];
	vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => frames.push(callback));
	vi.stubGlobal('cancelAnimationFrame', () => {});
	let now = 1000;
	vi.spyOn(performance, 'now').mockImplementation(() => now);
	const { createEffectBox } = await import('./stage');

	const host = document.createElement('div');
	const canvas = document.createElement('canvas');
	host.append(canvas);
	document.body.append(host);
	Object.defineProperties(host, { clientWidth: { value: 200 }, clientHeight: { value: 200 } });
	/* The background keeps reporting the old colour, as it does at the start of a CSS transition. */
	host.style.backgroundColor = '#101113';
	host.style.setProperty('--fx-bg', '#101113');
	host.style.setProperty('--fx-ink', '#f4f4f5');
	const step = () => { now += 600; frames.splice(0).forEach((frame) => frame(now)); };

	const box = createEffectBox(host, canvas, { instant: true })!;
	step();
	expect(filled.at(-1)).toBe('rgb(16 17 19)');
	host.style.setProperty('--fx-bg', '#f2f3f6');
	host.style.setProperty('--fx-ink', '#19191c');
	document.documentElement.classList.add('light');
	await Promise.resolve();
	step();
	expect(filled.at(-1)).toBe('rgb(242 243 246)');
	box.destroy();
});
