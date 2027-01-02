// 면의 크기가 바뀔 때의 카메라: 손대지 않았거나 창이 바뀌면 다시 맞추고, 그 밖에는 확대를 유지한다.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render } from '@testing-library/svelte';
import { tick } from 'svelte';
import TopologyCanvas from '../TopologyCanvas.svelte';
import { P, makeFixture, makeTraffic } from './fixtures';

const size = { w: 0, h: 0 };
const observers = new Set<() => void>();

class FakeResizeObserver {
	#run: () => void;
	constructor(callback: ResizeObserverCallback) { this.#run = () => callback([], this as unknown as ResizeObserver); }
	observe() { observers.add(this.#run); }
	unobserve() {}
	disconnect() { observers.delete(this.#run); }
}

async function resize(w: number, h: number) {
	size.w = w;
	size.h = h;
	for (const run of observers) run();
	await tick();
}

function view() {
	const t = document.querySelector<HTMLDivElement>('.topology-world')!.style.transform;
	const m = /translate\(([-\d.]+)px, ([-\d.]+)px\) scale\(([\d.]+)\)/.exec(t)!;
	return { panX: Number(m[1]), panY: Number(m[2]), k: Number(m[3]) };
}

const flushFrame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));

describe('TopologyCanvas in a filled work area', () => {
	beforeEach(() => {
		localStorage.clear();
		size.w = 1200;
		size.h = 700;
		vi.stubGlobal('ResizeObserver', FakeResizeObserver);
		vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(() => size.w);
		vi.spyOn(Element.prototype, 'clientHeight', 'get').mockImplementation(() => size.h);
	});
	afterEach(() => {
		cleanup();
		observers.clear();
		vi.unstubAllGlobals();
		vi.restoreAllMocks();
		localStorage.clear();
	});

	async function renderCanvas() {
		render(TopologyCanvas, { props: { data: makeFixture(), traffic: makeTraffic(), projectId: P, showAll: false } });
		await tick();
		return view();
	}

	it('손대지 않은 화면은 면 크기에 다시 맞춘다', async () => {
		const fitted = await renderCanvas();
		await resize(600, 350);
		expect(view().k).toBeLessThan(fitted.k);
	});

	it('확대한 화면은 상세 패널처럼 면만 좁아질 때 배율과 가운데를 유지한다', async () => {
		await renderCanvas();
		const viewport = document.querySelector('.viewport')!;
		await fireEvent.wheel(viewport, { deltaY: -100 });
		await flushFrame();
		const zoomed = view();
		await resize(800, 700);
		expect(view().k).toBeCloseTo(zoomed.k, 5);
		expect(view().panX).toBeCloseTo(zoomed.panX - 200, 3);
		expect(view().panY).toBeCloseTo(zoomed.panY, 3);
	});

	it('창 크기가 바뀌면 확대한 화면도 다시 맞춘다', async () => {
		const fitted = await renderCanvas();
		await fireEvent.wheel(document.querySelector('.viewport')!, { deltaY: -100 });
		await flushFrame();
		window.dispatchEvent(new Event('resize'));
		await resize(600, 350);
		expect(view().k).toBeLessThan(fitted.k);
	});
});
