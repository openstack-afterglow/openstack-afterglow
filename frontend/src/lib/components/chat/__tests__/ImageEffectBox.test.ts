import { cleanup, render } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ImageEffectBox from '../ImageEffectBox.svelte';

afterEach(() => { cleanup(); vi.useRealTimers(); });
const box = (container: HTMLElement) => container.querySelector('[data-effect-phase]')!;

it('shows no dots before 300ms, then draft and refining wording', async () => {
	vi.useFakeTimers();
	const view = render(ImageEffectBox, { generating: true });
	expect(box(view.container).getAttribute('data-effect-phase')).toBe('quiet');
	expect(view.container.querySelector('canvas')).toBeNull();
	await vi.advanceTimersByTimeAsync(300);
	expect(view.container.querySelector('canvas')).not.toBeNull();
	expect(view.container.textContent).toContain('초안을 만드는 중…');
	await vi.advanceTimersByTimeAsync(1000);
	expect(view.container.textContent).toContain('세부를 다듬는 중…');
});

it('lets an image that is ready at once appear directly, only after decoding', async () => {
	let finish!: () => void;
	const decode = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
	Object.defineProperty(HTMLImageElement.prototype, 'decode', { configurable: true, value: decode });
	try {
		const view = render(ImageEffectBox, { src: 'blob:ready', alt: 'ready', generating: true });
		const image = view.container.querySelector('img')!;
		expect(image.classList.contains('pending')).toBe(true);
		finish();
		await vi.waitFor(() => expect(box(view.container).getAttribute('data-effect-phase')).toBe('shown'));
		expect(image.classList.contains('direct')).toBe(true);
		expect(view.container.querySelector('canvas')).toBeNull();
	} finally {
		Reflect.deleteProperty(HTMLImageElement.prototype, 'decode');
	}
});

it('stops with the reason when the request failed', () => {
	const view = render(ImageEffectBox, { generating: true, failure: { title: '실패했습니다', detail: '원인' } });
	expect(box(view.container).getAttribute('data-effect-phase')).toBe('failed');
	expect(view.getByRole('alert').textContent).toContain('원인');
});
